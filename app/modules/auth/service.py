"""Creating, checking and revoking API keys. Does not commit (the caller owns the transaction)."""

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.constants import KEY_PREFIX, KEY_RANDOM_BYTES, VISIBLE_LENGTH
from app.modules.auth.models import ApiKey, User


def hash_key(key: str) -> str:
    # A fast hash is enough: the key is 256 random bits, so it cannot be guessed by brute force
    # (slow hashes such as bcrypt exist to protect weak, human-chosen passwords).
    return hashlib.sha256(key.encode()).hexdigest()


async def create_api_key(session: AsyncSession, user_name: str) -> str:
    """Issue a key, creating the user if needed. The returned key cannot be shown again."""
    user = await session.scalar(select(User).where(User.name == user_name))
    if user is None:
        user = User(name=user_name)
        session.add(user)
        await session.flush()
    key = KEY_PREFIX + secrets.token_urlsafe(KEY_RANDOM_BYTES)
    session.add(ApiKey(user_id=user.id, prefix=key[:VISIBLE_LENGTH], key_hash=hash_key(key)))
    await session.flush()
    return key


async def find_active_user(session: AsyncSession, key: str) -> User | None:
    """The owner of a key that is valid right now, or None."""
    return await session.scalar(
        select(User)
        .join(ApiKey, ApiKey.user_id == User.id)
        .where(
            ApiKey.key_hash == hash_key(key),
            ApiKey.revoked_at.is_(None),
            User.is_active.is_(True),
        )
    )


async def list_api_keys(session: AsyncSession) -> list[tuple[str, ApiKey]]:
    result = await session.execute(
        select(User.name, ApiKey).join(ApiKey, ApiKey.user_id == User.id).order_by(ApiKey.id)
    )
    return [(name, key) for name, key in result.all()]


async def revoke_api_key(session: AsyncSession, prefix: str) -> int:
    """Revoke the active keys with this visible prefix. Returns how many were revoked."""
    keys = await session.scalars(
        select(ApiKey).where(ApiKey.prefix == prefix, ApiKey.revoked_at.is_(None))
    )
    count = 0
    for key in keys:
        key.revoked_at = datetime.now(UTC)
        count += 1
    return count
