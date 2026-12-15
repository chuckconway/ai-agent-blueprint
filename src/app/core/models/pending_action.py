"""Model for an irreversible action that waits for the user's decision."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base, TimestampMixin, UUIDMixin


class ActionStatus(StrEnum):
    """Where an action stands.

    UNKNOWN means it was started and may or may not have happened, so it must not be
    reported as failed or run again without someone checking.
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


class PendingAction(UUIDMixin, TimestampMixin, Base):
    """A tool call the agent asked for, with the exact arguments the user is shown."""

    __tablename__ = "pending_actions"

    message_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(100))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON)  # not JSONB, which reorders keys and rewrites numbers
    status: Mapped[str] = mapped_column(String(20), default=ActionStatus.PENDING)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(Text)
