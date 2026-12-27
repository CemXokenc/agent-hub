"""Tables of the assistant module."""

from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, allowed_values
from app.modules.assistant.constants import (
    CHANNEL_MAX_LENGTH,
    KIND_MAX_LENGTH,
    MODEL_NAME_MAX_LENGTH,
    ROLE_MAX_LENGTH,
    TOOL_NAME_MAX_LENGTH,
    AnswerKind,
    Channel,
    MessageRole,
)


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (allowed_values("channel", Channel),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(CHANNEL_MAX_LENGTH))


class Message(TimestampMixin, Base):
    """One side of a turn. A tool call is stored on the answer (at most one per turn)."""

    __tablename__ = "messages"
    __table_args__ = (
        allowed_values("role", MessageRole),
        CheckConstraint("tool_args IS NULL OR tool_name IS NOT NULL", name="tool_args_have_tool"),
        CheckConstraint("tokens >= 0", name="tokens_not_negative"),
        allowed_values("kind", AnswerKind),
        CheckConstraint("kind IS NULL OR role = 'assistant'", name="kind_on_answers"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(ROLE_MAX_LENGTH))
    content: Mapped[str] = mapped_column(Text)
    tool_name: Mapped[str | None] = mapped_column(String(TOOL_NAME_MAX_LENGTH))
    # none_as_null: Python None must be SQL NULL, not the JSON value `null`.
    tool_args: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    model: Mapped[str | None] = mapped_column(String(MODEL_NAME_MAX_LENGTH))
    tokens: Mapped[int | None]
    # Of an answer, for reviewing the quality; NULL in rows stored before these columns.
    kind: Mapped[str | None] = mapped_column(String(KIND_MAX_LENGTH))
    detail: Mapped[str | None] = mapped_column(Text)  # why it was rejected, as we were told
