from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class InjuryRecordResponse(BaseModel):
    injury_id: int = Field(..., description="Local historical Injury record ID")
    local_match_id: int = Field(..., description="Local canonical Match ID")
    provider: str = Field(..., description="Provider namespace")
    provider_fixture_id: int = Field(..., description="API-Football fixture ID")
    provider_player_id: str | None = Field(None, description="Provider Player ID")
    local_player_id: int | None = Field(None, description="Local canonical Player ID")
    player_name: str | None = Field(None, description="Provider Player name")
    player_photo: str | None = Field(None, description="Provider Player photo URL")
    provider_team_id: str | None = Field(None, description="Provider Team ID")
    local_team_id: int | None = Field(None, description="Local canonical Team ID")
    team_name: str | None = Field(None, description="Provider Team name")
    team_logo: str | None = Field(None, description="Provider Team logo URL")
    identity_state: Literal["RESOLVED", "UNRESOLVED", "COLLISION"] = Field(
        ...,
        description="Identity-resolution state",
    )
    provider_type_raw: str | None = Field(None, description="Original provider type")
    provider_reason_raw: str | None = Field(None, description="Original provider reason")
    availability_status: Literal[
        "CONFIRMED_UNAVAILABLE",
        "QUESTIONABLE",
        "UNKNOWN",
    ] = Field(..., description="Normalized availability state")
    absence_category: Literal["INJURY", "SUSPENSION", "OTHER", "UNKNOWN"] = Field(
        ...,
        description="Conservative normalized absence category",
    )
    status: Literal["ACTIVE", "INACTIVE"] = Field(
        ...,
        description="Stored snapshot-presence state",
    )
    first_seen_at: datetime = Field(..., description="First successful observation")
    last_seen_at: datetime = Field(..., description="Latest successful observation")
    created_at: datetime = Field(..., description="Local creation timestamp")
    updated_at: datetime = Field(..., description="Local update timestamp")

    @model_validator(mode="before")
    @classmethod
    def extract_raw_payload_display_fields(cls, data):
        if isinstance(data, dict):
            values = dict(data)
            raw_payload = data.get("raw_payload")
        else:
            values = {
                name: getattr(data, name)
                for name in cls.model_fields
                if hasattr(data, name)
            }
            raw_payload = getattr(data, "raw_payload", None)

        player = raw_payload.get("player") if isinstance(raw_payload, dict) else None
        team = raw_payload.get("team") if isinstance(raw_payload, dict) else None

        values["player_name"] = cls._payload_text(
            player.get("name") if isinstance(player, dict) else None
        )
        values["player_photo"] = cls._payload_text(
            player.get("photo") if isinstance(player, dict) else None
        )
        values["team_name"] = cls._payload_text(
            team.get("name") if isinstance(team, dict) else None
        )
        values["team_logo"] = cls._payload_text(
            team.get("logo") if isinstance(team, dict) else None
        )
        return values

    @staticmethod
    def _payload_text(value: object) -> str | None:
        if not isinstance(value, str):
            return None
        normalized = value.strip()
        return normalized or None

    class Config:
        from_attributes = True


class InjuryResponse(BaseModel):
    local_match_id: int = Field(..., description="Local canonical Match ID")
    sync_status: str | None = Field(None, description="Current fixture sync status")
    last_success_at: datetime | None = Field(
        None,
        description="Latest successful provider observation for the current fixture",
    )
    freshness: Literal["fresh", "stale", "not_checked"] = Field(
        "not_checked",
        description="Age of the latest successful current-fixture observation",
    )
    snapshot_completeness: Literal["unknown"] = Field(
        "unknown",
        description="Provider snapshot completeness is not verified",
    )
    records: list[InjuryRecordResponse] = Field(
        default_factory=list,
        description="Injury records stored for the Match",
    )


class InjurySyncResponse(BaseModel):
    local_match_id: int | None = Field(None, description="Local canonical Match ID")
    provider_fixture_id: int | None = Field(
        None,
        description="API-Football fixture ID",
    )
    state: str = Field(..., description="Synchronization outcome")
    sync_status: str | None = Field(None, description="Durable sync status")
    records_created: int = Field(0, description="Initial records created")
    provider_state: str | None = Field(None, description="Provider response state")
    next_eligible_at: datetime | None = Field(
        None,
        description="Next scheduled refresh or retry time",
    )
    freshness: Literal["fresh", "stale", "not_checked"] | None = Field(
        None,
        description="Age of the latest successful current-fixture observation",
    )
    snapshot_completeness: Literal["unknown"] = Field(
        "unknown",
        description="Provider snapshot completeness is not verified",
    )
    error_code: str | None = Field(None, description="Structured error code")
    error_message: str | None = Field(None, description="Sanitized error detail")
