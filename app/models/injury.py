from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from app.db import Base


class MatchInjury(Base):
    __tablename__ = "match_injuries"
    __table_args__ = (
        CheckConstraint(
            "identity_state IN ('RESOLVED', 'UNRESOLVED', 'COLLISION')",
            name="ck_match_injuries_identity_state",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_match_injuries_status",
        ),
        CheckConstraint(
            "availability_status IN ('CONFIRMED_UNAVAILABLE', 'QUESTIONABLE', 'UNKNOWN')",
            name="ck_match_injuries_availability_status",
        ),
        CheckConstraint(
            "absence_category IN ('INJURY', 'SUSPENSION', 'OTHER', 'UNKNOWN')",
            name="ck_match_injuries_absence_category",
        ),
        Index("ix_match_injuries_match_status", "local_match_id", "status"),
        Index(
            "ix_match_injuries_match_provider_player",
            "local_match_id",
            "provider_player_id",
        ),
        Index(
            "ix_match_injuries_match_fingerprint",
            "local_match_id",
            "record_fingerprint",
        ),
        Index("ix_match_injuries_local_player", "local_player_id"),
        Index("ix_match_injuries_local_team", "local_team_id"),
    )

    injury_id = Column(Integer, primary_key=True, autoincrement=True)
    local_match_id = Column(
        Integer,
        ForeignKey("matches.local_match_id", ondelete="SET NULL"),
        nullable=True,
    )
    provider = Column(String(50), nullable=False, server_default="api-football")
    provider_fixture_id = Column(Integer, nullable=False)
    record_fingerprint = Column(String(64), nullable=True)
    identity_state = Column(
        String(20),
        nullable=False,
        server_default="UNRESOLVED",
    )
    provider_player_id = Column(String(100), nullable=True)
    local_player_id = Column(
        Integer,
        ForeignKey("players.player_id", ondelete="RESTRICT"),
        nullable=True,
    )
    provider_team_id = Column(String(100), nullable=True)
    local_team_id = Column(
        Integer,
        ForeignKey("teams.team_id", ondelete="RESTRICT"),
        nullable=True,
    )
    provider_type_raw = Column(String(255), nullable=True)
    provider_reason_raw = Column(Text, nullable=True)
    availability_status = Column(
        String(30),
        nullable=False,
        server_default="UNKNOWN",
    )
    absence_category = Column(
        String(30),
        nullable=False,
        server_default="UNKNOWN",
    )
    raw_payload = Column(JSONB, nullable=False)
    status = Column(String(10), nullable=False, server_default="ACTIVE")
    first_seen_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    last_seen_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MatchInjurySyncState(Base):
    __tablename__ = "match_injury_sync_states"
    __table_args__ = (
        CheckConstraint(
            "sync_status IN ('PENDING', 'SUCCESS', 'SUCCESS_EMPTY', "
            "'FAILED', 'UNSUPPORTED', 'IDENTITY_ERROR')",
            name="ck_match_injury_sync_states_sync_status",
        ),
        CheckConstraint(
            "consecutive_failure_count >= 0",
            name="ck_match_injury_sync_states_failure_count_nonnegative",
        ),
        UniqueConstraint(
            "local_match_id",
            "provider",
            name="uq_match_injury_sync_states_match_provider",
        ),
        Index(
            "ix_match_injury_sync_states_status_next",
            "sync_status",
            "next_eligible_at",
        ),
    )

    sync_state_id = Column(Integer, primary_key=True, autoincrement=True)
    local_match_id = Column(
        Integer,
        ForeignKey("matches.local_match_id", ondelete="CASCADE"),
        nullable=False,
    )
    provider = Column(String(50), nullable=False, server_default="api-football")
    provider_fixture_id = Column(Integer, nullable=False)
    sync_status = Column(
        String(30),
        nullable=False,
        server_default="PENDING",
    )
    last_attempt_at = Column(DateTime(timezone=True), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    last_record_count = Column(Integer, nullable=True)
    last_error_category = Column(String(50), nullable=True)
    last_error = Column(Text, nullable=True)
    next_eligible_at = Column(DateTime(timezone=True), nullable=True)
    consecutive_failure_count = Column(
        Integer,
        nullable=False,
        server_default="0",
    )
    claim_token = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
