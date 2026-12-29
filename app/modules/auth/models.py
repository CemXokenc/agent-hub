"""Tables of the auth module."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, TimestampMixin, allowed_values
from app.modules.auth.constants import (
    DISPLAY_NAME_MAX_LENGTH,
    EXTERNAL_ID_MAX_LENGTH,
    KEY_HASH_LENGTH,
    KEY_PREFIX_MAX_LENGTH,
    PROVIDER_MAX_LENGTH,
    USER_NAME_MAX_LENGTH,
    IdentityProvider,
)


class User(TimestampMixin, Base):
    """A person (or a client such as a bot) allowed to change data."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(USER_NAME_MAX_LENGTH), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    is_admin: Mapped[bool] = mapped_column(default=False, server_default=false())


class UserIdentity(TimestampMixin, Base):
    """A messenger account of a user."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "external_id", name="uq_user_identities_provider_external_id"),
        allowed_values("provider", IdentityProvider),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(PROVIDER_MAX_LENGTH))
    external_id: Mapped[str] = mapped_column(String(EXTERNAL_ID_MAX_LENGTH))
    display_name: Mapped[str] = mapped_column(String(DISPLAY_NAME_MAX_LENGTH))  # for the owner


class ApiKey(TimestampMixin, Base):
    """Only a hash of the key is stored: a leaked database does not leak usable keys."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    prefix: Mapped[str] = mapped_column(
        String(KEY_PREFIX_MAX_LENGTH)
    )  # visible part, to tell keys apart
    key_hash: Mapped[str] = mapped_column(String(KEY_HASH_LENGTH), unique=True)  # SHA-256, hex
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginCode(TimestampMixin, Base):
    """A one-time code that opens a web session. Only its hash is stored."""

    __tablename__ = "login_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(KEY_HASH_LENGTH), unique=True)  # SHA-256, hex
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebSession(TimestampMixin, Base):
    """A logged-in browser. Only the hash of its token is stored."""

    __tablename__ = "web_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(KEY_HASH_LENGTH), unique=True)  # SHA-256, hex
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
