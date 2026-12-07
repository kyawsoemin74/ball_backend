from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.sql import func

from app.db import Base


class PlayerTeamTransferEvidence(Base):
    __tablename__ = "player_team_transfer_evidence"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'REJECTED')",
            name="ck_player_team_transfer_evidence_status",
        ),
        CheckConstraint(
            "old_team_id IS NULL OR new_team_id IS NULL OR old_team_id != new_team_id",
            name="ck_player_team_transfer_evidence_team_difference",
        ),
        CheckConstraint(
            "(status != 'CONFIRMED') OR "
            "(confirmed_at IS NOT NULL AND old_membership_id IS NOT NULL "
            "AND new_membership_id IS NOT NULL)",
            name="ck_player_team_transfer_confirmed_evidence",
        ),
        CheckConstraint(
            "(status != 'CANCELLED') OR "
            "(cancelled_at IS NOT NULL AND cancellation_reason IS NOT NULL)",
            name="ck_player_team_transfer_cancelled_evidence",
        ),
        CheckConstraint(
            "(status != 'REJECTED') OR "
            "(rejected_at IS NOT NULL AND rejection_reason IS NOT NULL)",
            name="ck_player_team_transfer_rejected_evidence",
        ),
        Index(
            "uq_player_team_transfer_pending",
            "provider",
            "player_id",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index(
            "uq_player_team_transfer_confirmed_identity",
            "provider",
            "player_id",
            "old_team_id",
            "new_team_id",
            "team_a_confirmation_generation",
            "team_b_last_generation",
            unique=True,
            postgresql_where=text("status = 'CONFIRMED'"),
        ),
        Index(
            "ix_player_team_transfer_evidence_player_status",
            "provider",
            "player_id",
            "status",
        ),
        Index(
            "ix_player_team_transfer_evidence_old_team",
            "old_team_id",
            "status",
        ),
        Index(
            "ix_player_team_transfer_evidence_new_team",
            "new_team_id",
            "status",
        ),
        Index(
            "ix_player_team_transfer_evidence_expiry",
            "expires_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
    )

    transfer_id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(50), nullable=False, server_default="api-football")
    player_id = Column(
        Integer,
        ForeignKey("players.player_id", name="fk_player_team_transfer_player"),
        nullable=False,
    )
    old_team_id = Column(
        Integer,
        ForeignKey("teams.team_id", name="fk_player_team_transfer_old_team"),
        nullable=True,
    )
    new_team_id = Column(
        Integer,
        ForeignKey("teams.team_id", name="fk_player_team_transfer_new_team"),
        nullable=True,
    )
    status = Column(String(20), nullable=False)
    first_observed_at = Column(DateTime(timezone=True), nullable=False)
    last_observed_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    rejected_at = Column(DateTime(timezone=True), nullable=True)
    cancellation_reason = Column(String(100), nullable=True)
    rejection_reason = Column(String(100), nullable=True)
    team_b_first_generation = Column(Integer, nullable=True)
    team_b_last_generation = Column(Integer, nullable=True)
    team_b_last_observed_at = Column(DateTime(timezone=True), nullable=True)
    team_a_first_omission_generation = Column(Integer, nullable=True)
    team_a_confirmation_generation = Column(Integer, nullable=True)
    team_a_last_observed_at = Column(DateTime(timezone=True), nullable=True)
    old_membership_id = Column(
        Integer,
        ForeignKey(
            "player_team_memberships.player_team_membership_id",
            name="fk_player_team_transfer_old_membership",
        ),
        nullable=True,
    )
    new_membership_id = Column(
        Integer,
        ForeignKey(
            "player_team_memberships.player_team_membership_id",
            name="fk_player_team_transfer_new_membership",
        ),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
