from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.player_repository import PlayerRepository
from app.repositories.player_team_membership_repository import PlayerTeamMembershipRepository
from app.repositories.player_team_transfer_evidence_repository import (
    CANCELLED,
    CONFIRMED,
    PENDING,
    REJECTED,
    PlayerTeamTransferEvidenceRepository,
)
from app.repositories.team_repository import TeamRepository
from app.repositories.team_squad_sync_state_repository import TeamSquadSyncStateRepository
from app.services.resource_lock import acquire_resource_lock, release_resource_lock


class PlayerMembershipIdentityConflict(RuntimeError):
    """Raised when a Squad observation conflicts with another current Team."""


class PresentPlayerOutcome(str, Enum):
    NORMAL_UPSERT = "NORMAL_UPSERT"
    PENDING_CREATED = "PENDING_CREATED"
    PENDING_UPDATED = "PENDING_UPDATED"
    TRANSFER_CONFIRMED = "TRANSFER_CONFIRMED"
    REAPPEARED_CANCELLED = "REAPPEARED_CANCELLED"
    REJECTED = "REJECTED"
    NO_WRITE = "NO_WRITE"


@dataclass(frozen=True)
class PresentPlayerReconciliation:
    outcome: PresentPlayerOutcome
    created: int = 0
    updated: int = 0


@asynccontextmanager
async def _membership_transition_scope(db: AsyncSession) -> AsyncIterator[None]:
    begin_nested = getattr(db, "begin_nested", None)
    if callable(begin_nested):
        async with begin_nested():
            yield
    else:
        yield


class PlayerTeamMembershipService:
    """Write orchestration for authoritative current squad membership."""

    def __init__(
        self,
        player_repository: PlayerRepository | None = None,
        team_repository: TeamRepository | None = None,
        membership_repository: PlayerTeamMembershipRepository | None = None,
        evidence_repository: PlayerTeamTransferEvidenceRepository | None = None,
        squad_sync_state_repository: TeamSquadSyncStateRepository | None = None,
    ) -> None:
        self.player_repository = player_repository or PlayerRepository()
        self.team_repository = team_repository or TeamRepository()
        self.membership_repository = membership_repository or PlayerTeamMembershipRepository()
        self.evidence_repository = evidence_repository
        self.squad_sync_state_repository = (
            squad_sync_state_repository or TeamSquadSyncStateRepository()
        )

    async def record_current_squad(
        self,
        db: AsyncSession,
        *,
        provider_team_id: int | str,
        provider_player_ids: list[str],
        provider: str = "api-football",
    ) -> dict[str, Any]:
        provider_team_id = str(provider_team_id)
        team = await self.team_repository.find_by_provider_identity(
            db, provider, provider_team_id
        )
        if team is None:
            return {
                "success": False,
                "reason": "team_master_not_found",
                "created": 0,
                "skipped": len(provider_player_ids),
            }

        created = 0
        skipped = 0
        conflicts = 0
        resolved_players = {}
        for provider_player_id in provider_player_ids:
            if not provider_player_id:
                skipped += 1
                continue
            player = await self.player_repository.get_by_provider_id(
                db, str(provider_player_id), provider
            )
            if player is None:
                skipped += 1
                continue
            resolved_players[int(player.player_id)] = player

        locks = []
        locked_player_ids = set()
        try:
            for player_id in sorted(resolved_players):
                lock = await acquire_resource_lock(
                    db,
                    "player",
                    f"{provider}:{player_id}",
                    blocking=True,
                )
                if lock is not None:
                    locks.append(lock)
                    locked_player_ids.add(player_id)

            for player_id in sorted(resolved_players):
                if player_id not in locked_player_ids:
                    skipped += 1
                    continue
                player = resolved_players[player_id]
                async with _membership_transition_scope(db):
                    current_membership = await self.membership_repository.get_current_membership(
                        db,
                        player_id=player.player_id,
                        provider=provider,
                    )
                    target_membership = await self.membership_repository.get_current_membership_by_team(
                        db,
                        player_id=player.player_id,
                        team_id=team.team_id,
                        provider=provider,
                    )

                    if target_membership is not None:
                        continue

                    if current_membership is not None and current_membership.team_id != team.team_id:
                        conflicts += 1
                        continue

                    timestamp = datetime.now(timezone.utc)
                    await self.membership_repository.upsert_current_squad_membership(
                        db,
                        player_id=player.player_id,
                        team_id=team.team_id,
                        provider=provider,
                        provider_team_id=provider_team_id,
                        valid_from=timestamp,
                    )
                created += 1
        finally:
            for lock in reversed(locks):
                await release_resource_lock(lock)

        return {
            "success": conflicts == 0,
            "reason": "current_membership_conflict" if conflicts else None,
            "team_id": team.team_id,
            "created": created,
            "skipped": skipped,
            "conflicts": conflicts,
        }

    async def _get_pending_transfer(
        self,
        db: AsyncSession,
        *,
        provider: str,
        player_id: int,
    ):
        if self.evidence_repository is None:
            return None
        evidence = await self.evidence_repository.get_pending(
            db,
            provider=provider,
            player_id=player_id,
        )
        if evidence is None:
            return None
        return evidence

    async def _try_confirm_transfer(
        self,
        db: AsyncSession,
        *,
        evidence,
        provider: str,
        observed_at: datetime,
    ) -> bool:
        if (
            evidence is None
            or evidence.status != PENDING
            or evidence.old_team_id is None
            or evidence.new_team_id is None
            or evidence.team_b_last_generation is None
            or evidence.team_a_confirmation_generation is None
        ):
            return False
        if evidence.expires_at is not None and evidence.expires_at <= observed_at:
            await self.evidence_repository.cancel_reappearance(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="STALE_EVIDENCE",
            )
            return False

        old_membership = await self.membership_repository.get_current_membership_by_team(
            db,
            player_id=evidence.player_id,
            team_id=evidence.old_team_id,
            provider=provider,
        )
        if old_membership is None:
            old_membership = await self.membership_repository.get_last_closed_membership(
                db,
                player_id=evidence.player_id,
                provider=provider,
                team_id=evidence.old_team_id,
            )

        if old_membership is None:
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="HISTORICAL_TEAM_A_MEMBERSHIP_UNVERIFIED",
            )
            return False

        target_membership = await self.membership_repository.get_current_membership_by_team(
            db,
            player_id=evidence.player_id,
            team_id=evidence.new_team_id,
            provider=provider,
        )
        current_membership = await self.membership_repository.get_current_membership(
            db,
            player_id=evidence.player_id,
            provider=provider,
        )
        if target_membership is not None and (
            current_membership is None
            or current_membership.team_id == evidence.new_team_id
        ):
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="CONFLICTING_TEAM_EVIDENCE",
            )
            return False
        if current_membership is not None and current_membership.team_id not in {
            evidence.old_team_id,
            evidence.new_team_id,
        }:
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="UNSAFE_CURRENT_MEMBERSHIP",
            )
            return False

        new_team = await self.team_repository.get_by_id(db, evidence.new_team_id)
        if new_team is None:
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="NEW_TEAM_NOT_FOUND",
            )
            return False
        new_team_provider_id = str(getattr(new_team, "provider_id", "") or "").strip()
        if not new_team_provider_id:
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="NEW_TEAM_PROVIDER_ID_MISSING",
            )
            return False

        async with _membership_transition_scope(db):
            if old_membership.is_current:
                await self.membership_repository.close_current_membership(
                    db,
                    membership=old_membership,
                    closed_at=observed_at,
                    end_reason="transfer_confirmed",
                )

            new_membership = await self.membership_repository.upsert_current_squad_membership(
                db,
                player_id=evidence.player_id,
                team_id=evidence.new_team_id,
                provider=provider,
                provider_team_id=new_team_provider_id,
                valid_from=observed_at,
                shirt_number=None,
                last_observed_at=observed_at,
                last_seen_generation=evidence.team_b_last_generation,
            )
            await self.evidence_repository.confirm(
                db,
                evidence=evidence,
                confirmed_at=observed_at,
                old_membership_id=int(old_membership.player_team_membership_id),
                new_membership_id=int(new_membership.player_team_membership_id),
            )
        return True

    async def _reconcile_team_b_appearance(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider_team_id: str,
        player_id: int,
        generation: int,
        observed_at: datetime,
        provider: str,
    ) -> bool:
        evidence = await self._get_pending_transfer(
            db,
            provider=provider,
            player_id=player_id,
        )
        current = await self.membership_repository.get_current_membership(
            db,
            player_id=player_id,
            provider=provider,
        )
        if evidence is not None:
            if evidence.expires_at is not None and evidence.expires_at <= observed_at:
                await self.evidence_repository.cancel_reappearance(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                    reason="STALE_EVIDENCE",
                )
                evidence = None

        if evidence is not None:
            if evidence.old_team_id == team_id:
                await self.evidence_repository.cancel_reappearance(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                )
                return False
            if evidence.new_team_id not in (None, team_id):
                await self.evidence_repository.reject(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                    reason="CONFLICTING_TEAM_EVIDENCE",
                )
                return False
            await self.evidence_repository.update_team_b_evidence(
                db,
                evidence=evidence,
                new_team_id=team_id,
                generation=generation,
                observed_at=observed_at,
            )
            evidence = await self._get_pending_transfer(
                db,
                provider=provider,
                player_id=player_id,
            )
            if evidence is not None:
                return await self._try_confirm_transfer(
                    db,
                    evidence=evidence,
                    provider=provider,
                    observed_at=observed_at,
                )
            return False

        if current is not None and current.team_id != team_id:
            await self.evidence_repository.create_pending(
                db,
                provider=provider,
                player_id=player_id,
                old_team_id=current.team_id,
                new_team_id=team_id,
                observed_at=observed_at,
                team_b_first_generation=generation,
                team_b_last_generation=generation,
                team_b_last_observed_at=observed_at,
                old_membership_id=getattr(current, "player_team_membership_id", None),
            )
            return True

        if current is None:
            closed = await self.membership_repository.get_last_closed_membership(
                db,
                player_id=player_id,
                provider=provider,
                team_id=team_id,
            )
            if closed is not None:
                state = await self.squad_sync_state_repository.get_by_team_id(
                    db,
                    closed.team_id,
                )
                if (
                    closed.last_seen_generation is not None
                    and state is not None
                    and state.successful_generation >= closed.last_seen_generation + 2
                ):
                    evidence = await self.evidence_repository.create_pending(
                        db,
                        provider=provider,
                        player_id=player_id,
                        old_team_id=closed.team_id,
                        new_team_id=team_id,
                        observed_at=observed_at,
                        team_a_first_omission_generation=closed.last_seen_generation + 1,
                        team_a_confirmation_generation=closed.last_seen_generation + 2,
                        team_a_last_observed_at=closed.valid_to or observed_at,
                        team_b_first_generation=generation,
                        team_b_last_generation=generation,
                        team_b_last_observed_at=observed_at,
                        old_membership_id=getattr(
                            closed,
                            "player_team_membership_id",
                            None,
                        ),
                    )
                    await self._try_confirm_transfer(
                        db,
                        evidence=evidence,
                        provider=provider,
                        observed_at=observed_at,
                    )
                    return True
        return False

    async def _upsert_present_membership(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider_team_id: str,
        player_id: int,
        shirt_number: int | None,
        generation: int,
        observed_at: datetime,
        provider: str,
    ) -> tuple[int, int]:
        async with _membership_transition_scope(db):
            existing = await self.membership_repository.get_current_membership_by_team(
                db,
                player_id=player_id,
                team_id=team_id,
                provider=provider,
            )
            current = await self.membership_repository.get_current_membership(
                db,
                player_id=player_id,
                provider=provider,
            )
            if current is not None and current.team_id != team_id:
                raise PlayerMembershipIdentityConflict(
                    "Player already has a current Membership at another Team"
                )
            await self.membership_repository.upsert_current_squad_membership(
                db,
                player_id=player_id,
                team_id=team_id,
                provider=provider,
                provider_team_id=provider_team_id,
                valid_from=observed_at,
                shirt_number=shirt_number,
                last_observed_at=observed_at,
                last_seen_generation=generation,
            )
        return (0, 1) if existing is not None else (1, 0)

    async def _reconcile_present_player(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider_team_id: str,
        player_id: int,
        shirt_number: int | None,
        generation: int,
        observed_at: datetime,
        provider: str,
    ) -> PresentPlayerReconciliation:
        evidence = await self._get_pending_transfer(
            db,
            provider=provider,
            player_id=player_id,
        )
        current = await self.membership_repository.get_current_membership(
            db,
            player_id=player_id,
            provider=provider,
        )

        if evidence is not None:
            if evidence.expires_at is not None and evidence.expires_at <= observed_at:
                await self.evidence_repository.cancel_reappearance(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                    reason="STALE_EVIDENCE",
                )
                evidence = None

        if evidence is not None:
            if evidence.old_team_id == team_id:
                await self.evidence_repository.cancel_reappearance(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                )
                created, updated = await self._upsert_present_membership(
                    db,
                    team_id=team_id,
                    provider_team_id=provider_team_id,
                    player_id=player_id,
                    shirt_number=shirt_number,
                    generation=generation,
                    observed_at=observed_at,
                    provider=provider,
                )
                return PresentPlayerReconciliation(
                    PresentPlayerOutcome.REAPPEARED_CANCELLED,
                    created=created,
                    updated=updated,
                )
            if evidence.new_team_id not in (None, team_id):
                await self.evidence_repository.reject(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                    reason="CONFLICTING_TEAM_EVIDENCE",
                )
                return PresentPlayerReconciliation(PresentPlayerOutcome.REJECTED)

            await self.evidence_repository.update_team_b_evidence(
                db,
                evidence=evidence,
                new_team_id=team_id,
                generation=generation,
                observed_at=observed_at,
            )
            evidence = await self._get_pending_transfer(
                db,
                provider=provider,
                player_id=player_id,
            )
            if evidence is not None:
                confirmed = await self._try_confirm_transfer(
                    db,
                    evidence=evidence,
                    provider=provider,
                    observed_at=observed_at,
                )
                return PresentPlayerReconciliation(
                    PresentPlayerOutcome.TRANSFER_CONFIRMED
                    if confirmed
                    else PresentPlayerOutcome.PENDING_UPDATED
                )
            return PresentPlayerReconciliation(PresentPlayerOutcome.PENDING_UPDATED)

        if current is not None and current.team_id != team_id:
            await self.evidence_repository.create_pending(
                db,
                provider=provider,
                player_id=player_id,
                old_team_id=current.team_id,
                new_team_id=team_id,
                observed_at=observed_at,
                team_b_first_generation=generation,
                team_b_last_generation=generation,
                team_b_last_observed_at=observed_at,
                old_membership_id=getattr(
                    current,
                    "player_team_membership_id",
                    None,
                ),
            )
            return PresentPlayerReconciliation(PresentPlayerOutcome.PENDING_CREATED)

        if current is None:
            closed = await self.membership_repository.get_last_closed_membership(
                db,
                player_id=player_id,
                provider=provider,
                team_id=team_id,
            )
            if closed is not None:
                state = await self.squad_sync_state_repository.get_by_team_id(
                    db,
                    team_id=closed.team_id,
                )
                if (
                    closed.last_seen_generation is not None
                    and state is not None
                    and state.successful_generation >= closed.last_seen_generation + 2
                ):
                    evidence = await self.evidence_repository.create_pending(
                        db,
                        provider=provider,
                        player_id=player_id,
                        old_team_id=closed.team_id,
                        new_team_id=team_id,
                        observed_at=observed_at,
                        team_a_first_omission_generation=closed.last_seen_generation + 1,
                        team_a_confirmation_generation=closed.last_seen_generation + 2,
                        team_a_last_observed_at=closed.valid_to or observed_at,
                        team_b_first_generation=generation,
                        team_b_last_generation=generation,
                        team_b_last_observed_at=observed_at,
                        old_membership_id=getattr(
                            closed,
                            "player_team_membership_id",
                            None,
                        ),
                    )
                    confirmed = await self._try_confirm_transfer(
                        db,
                        evidence=evidence,
                        provider=provider,
                        observed_at=observed_at,
                    )
                    return PresentPlayerReconciliation(
                        PresentPlayerOutcome.TRANSFER_CONFIRMED
                        if confirmed
                        else PresentPlayerOutcome.PENDING_UPDATED
                    )

        created, updated = await self._upsert_present_membership(
            db,
            team_id=team_id,
            provider_team_id=provider_team_id,
            player_id=player_id,
            shirt_number=shirt_number,
            generation=generation,
            observed_at=observed_at,
            provider=provider,
        )
        return PresentPlayerReconciliation(
            PresentPlayerOutcome.NORMAL_UPSERT,
            created=created,
            updated=updated,
        )

    async def _reconcile_team_a_omission(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider_team_id: str,
        player_id: int,
        generation: int,
        observed_at: datetime,
        provider: str,
    ) -> int:
        evidence = await self._get_pending_transfer(
            db,
            provider=provider,
            player_id=player_id,
        )
        if evidence is not None:
            if evidence.expires_at is not None and evidence.expires_at <= observed_at:
                await self.evidence_repository.cancel_reappearance(
                    db,
                    evidence=evidence,
                    observed_at=observed_at,
                    reason="STALE_EVIDENCE",
                )
                evidence = None

        if evidence is None:
            evidence = await self.evidence_repository.create_pending(
                db,
                provider=provider,
                player_id=player_id,
                old_team_id=team_id,
                new_team_id=None,
                observed_at=observed_at,
                team_a_first_omission_generation=generation,
                team_a_last_observed_at=observed_at,
            )
            return evidence.transfer_id

        if evidence.old_team_id not in (None, team_id):
            await self.evidence_repository.reject(
                db,
                evidence=evidence,
                observed_at=observed_at,
                reason="CONFLICTING_TEAM_EVIDENCE",
            )
            return evidence.transfer_id

        if evidence.team_a_first_omission_generation is None:
            evidence.team_a_first_omission_generation = generation
            evidence.team_a_last_observed_at = observed_at
            evidence.last_observed_at = observed_at
            evidence.expires_at = observed_at + timedelta(days=7)
        elif evidence.team_a_confirmation_generation is None:
            if generation == evidence.team_a_first_omission_generation + 1:
                evidence.team_a_confirmation_generation = generation
            elif generation > evidence.team_a_first_omission_generation + 1:
                evidence.team_a_first_omission_generation = generation
                evidence.team_a_confirmation_generation = None
            evidence.team_a_last_observed_at = observed_at
            evidence.last_observed_at = observed_at
            evidence.expires_at = observed_at + timedelta(days=7)

        await db.flush()
        await self._try_confirm_transfer(
            db,
            evidence=evidence,
            provider=provider,
            observed_at=observed_at,
        )
        return evidence.transfer_id

    async def record_complete_squad(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider_team_id: str,
        players: list[dict[str, Any]],
        generation: int,
        observed_at: datetime,
        provider: str = "api-football",
        advance_omission_evidence: bool = True,
    ) -> dict[str, Any]:
        team = await self.team_repository.get_by_id(db, team_id)
        if (
            team is None
            or getattr(team, "provider", None) != provider
            or str(getattr(team, "provider_id", "")) != str(provider_team_id)
        ):
            raise PlayerMembershipIdentityConflict(
                "Local Team does not match the provider Squad identity"
            )

        normalized_players = sorted(players, key=lambda row: int(row["player_id"]))
        player_ids = [int(row["player_id"]) for row in normalized_players]
        if len(set(player_ids)) != len(player_ids):
            raise PlayerMembershipIdentityConflict(
                "Squad snapshot resolves multiple provider identities to one Player"
            )

        preliminary_team_player_ids = (
            await self.membership_repository.get_current_membership_player_ids_for_team(
                db,
                team_id=team_id,
                provider=provider,
            )
        )
        locked_player_ids = sorted(set(player_ids).union(preliminary_team_player_ids))
        locks = []
        try:
            for player_id in locked_player_ids:
                lock = await acquire_resource_lock(
                    db,
                    "player",
                    f"{provider}:{player_id}",
                    blocking=True,
                )
                if lock is None:
                    raise PlayerMembershipIdentityConflict(
                        "Could not acquire Player membership lock"
                    )
                locks.append(lock)

            if self.evidence_repository is None:
                for player in normalized_players:
                    current = await self.membership_repository.get_current_membership(
                        db,
                        player_id=int(player["player_id"]),
                        provider=provider,
                    )
                    if current is not None and current.team_id != team_id:
                        raise PlayerMembershipIdentityConflict(
                            "Player already has a current Membership at another Team"
                        )

            created = 0
            updated = 0
            if self.evidence_repository is not None:
                await self.evidence_repository.expire_due(
                    db,
                    now=observed_at,
                    player_ids=locked_player_ids,
                )

            if self.evidence_repository is not None:
                for player in normalized_players:
                    result = await self._reconcile_present_player(
                        db,
                        team_id=team_id,
                        provider_team_id=provider_team_id,
                        player_id=int(player["player_id"]),
                        shirt_number=player.get("shirt_number"),
                        generation=generation,
                        observed_at=observed_at,
                        provider=provider,
                    )
                    created += result.created
                    updated += result.updated
            else:
                for player in normalized_players:
                    created_delta, updated_delta = await self._upsert_present_membership(
                        db,
                        team_id=team_id,
                        provider_team_id=provider_team_id,
                        player_id=int(player["player_id"]),
                        shirt_number=player.get("shirt_number"),
                        generation=generation,
                        observed_at=observed_at,
                        provider=provider,
                    )
                    created += created_delta
                    updated += updated_delta

            if advance_omission_evidence:
                await self.membership_repository.initialize_unobserved_memberships(
                    db,
                    team_id=team_id,
                    provider=provider,
                    generation=generation - 1,
                    player_ids=locked_player_ids,
                )

            transfer_pending_player_ids: set[int] = set()
            if advance_omission_evidence and self.evidence_repository is not None:
                current_team_memberships = (
                    await self.membership_repository.get_current_memberships_for_team(
                        db,
                        team_id=team_id,
                        provider=provider,
                        player_ids=locked_player_ids,
                    )
                )
                present_player_ids = set(player_ids)
                for membership in current_team_memberships:
                    player_id = int(membership.player_id)
                    if player_id in present_player_ids:
                        continue
                    await self._reconcile_team_a_omission(
                        db,
                        team_id=team_id,
                        provider_team_id=provider_team_id,
                        player_id=player_id,
                        generation=generation,
                        observed_at=observed_at,
                        provider=provider,
                    )
                    pending = await self._get_pending_transfer(
                        db,
                        provider=provider,
                        player_id=player_id,
                    )
                    if pending is not None and pending.status == PENDING:
                        transfer_pending_player_ids.add(player_id)

            closed = 0
            if advance_omission_evidence:
                closed = await self.membership_repository.close_memberships_missing_for_two_generations(
                    db,
                    team_id=team_id,
                    provider=provider,
                    generation=generation,
                    closed_at=observed_at,
                    locked_player_ids=locked_player_ids,
                    excluded_player_ids=sorted(transfer_pending_player_ids),
                )
            return {
                "team_id": team_id,
                "created": created,
                "updated": updated,
                "closed": closed,
                "generation": generation,
            }
        finally:
            for lock in reversed(locks):
                await release_resource_lock(lock)