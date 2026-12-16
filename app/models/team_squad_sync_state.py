from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.sql import func

from app.db import Base


class TeamSquadSyncState(Base):
    __tablename__ = "team_squad_sync_state"
    __table_args__ = (
        CheckConstraint(
            "last_attempt_outcome IS NULL OR last_attempt_outcome IN "
            "('SUCCESS_COMPLETE', 'SUCCESS_EMPTY', 'PARTIAL', 'FAILED', 'IDENTITY_ERROR')",
            name="ck_team_squad_sync_state_outcome",
        ),
        CheckConstraint(
            "sync_status IN "
            "('PENDING', 'CLAIMED', 'RUNNING', 'COMMITTING', 'RETRY_WAIT', "
            "'FAILED', 'EXHAUSTED', 'SUCCESS')",
            name="ck_team_squad_sync_state_status",
        ),
        CheckConstraint("retry_count >= 0", name="ck_team_squad_sync_state_retry_count"),
        CheckConstraint(
            "last_provider_attempt_count IS NULL OR last_provider_attempt_count >= 0",
            name="ck_team_squad_sync_state_attempt_count",
        ),
        CheckConstraint(
            "last_page_count IS NULL OR last_page_count >= 0",
            name="ck_team_squad_sync_state_page_count",
        ),
        CheckConstraint(
            "snapshot_digest_version IS NULL OR snapshot_digest_version > 0",
            name="ck_team_squad_sync_state_digest_version",
        ),
    )

    team_id = Column(
        Integer,
        ForeignKey("teams.team_id"),
        primary_key=True,
    )
    successful_generation = Column(
        Integer,
        nullable=False,
        server_default="0",
    )
    last_accepted_snapshot_digest = Column(String(64), nullable=True)
    snapshot_digest_version = Column(Integer, nullable=True)
    last_attempted_at = Column(DateTime(timezone=True), nullable=True)
    last_attempt_outcome = Column(String(30), nullable=True)
    last_complete_at = Column(DateTime(timezone=True), nullable=True)
    last_complete_player_count = Column(Integer, nullable=True)
    last_error_code = Column(String(100), nullable=True)
    sync_status = Column(
        String(30),
        nullable=False,
        server_default="PENDING",
    )
    next_retry_at = Column(DateTime(timezone=True), nullable=True)
    retry_count = Column(
        Integer,
        nullable=False,
        server_default="0",
    )
    lease_owner = Column(String(100), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    claim_token = Column(String(36), nullable=True)
    last_error_category = Column(String(50), nullable=True)
    last_provider_attempt_count = Column(Integer, nullable=True)
    last_page_count = Column(Integer, nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
