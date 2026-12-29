"""API keys and login codes of the web chat. Does not commit (the caller owns the transaction)."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.constants import (
    IDENTITY_NAME_SEPARATOR,
    KEY_PREFIX,
    KEY_RANDOM_BYTES,
    LOGIN_CODE_RANDOM_BYTES,
    LOGIN_CODE_TTL_MINUTES,
    SESSION_TOKEN_RANDOM_BYTES,
    SESSION_TTL_DAYS,
    USER_NAME_MAX_LENGTH,
    VISIBLE_LENGTH,
    IdentityProvider,
)
from app.modules.auth.models import ApiKey, LoginCode, User, UserIdentity, WebSession


def hash_key(key: str) -> str:
    # A fast hash is enough: the key is 256 random bits, so it cannot be guessed by brute force
    # (slow hashes such as bcrypt exist to protect weak, human-chosen passwords).
    return hashlib.sha256(key.encode()).hexdigest()


def _checked_name(user_name: str) -> str:
    """A name a person may give to a user. Raises ValueError."""
    name = user_name.strip()
    if not 0 < len(name) <= USER_NAME_MAX_LENGTH:
        raise ValueError(f"The name must be 1-{USER_NAME_MAX_LENGTH} characters long")
    if IDENTITY_NAME_SEPARATOR in name:
        raise ValueError(f"'{IDENTITY_NAME_SEPARATOR}' is reserved for the users of the bots")
    return name


async def _get_or_create_user(session: AsyncSession, name: str) -> User:
    user = await session.scalar(select(User).where(User.name == name))
    if user is None:
        user = User(name=name)
        session.add(user)
        await session.flush()
    return user


async def create_api_key(session: AsyncSession, user_name: str) -> str:
    """Issue a key, creating the user if needed. The returned key cannot be shown again.

    Raises ValueError for a name that cannot be used.
    """
    user = await _get_or_create_user(session, _checked_name(user_name))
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


async def create_login_code(session: AsyncSession, user_name: str, *, admin: bool = False) -> str:
    """Issue a one-time login code, creating the user if needed.

    `admin=True` makes the user an admin; `False` leaves the flag as it is. Raises ValueError
    for a name that cannot be stored and for a blocked user.
    """
    name = _checked_name(user_name)
    user = await _get_or_create_user(session, name)
    if not user.is_active:
        raise ValueError(f"The user {name} is blocked")
    if admin:
        user.is_admin = True
    code = secrets.token_urlsafe(LOGIN_CODE_RANDOM_BYTES)
    expires_at = datetime.now(UTC) + timedelta(minutes=LOGIN_CODE_TTL_MINUTES)
    # The same fast hash as for API keys: the code is random, not chosen by a person.
    session.add(LoginCode(user_id=user.id, code_hash=hash_key(code), expires_at=expires_at))
    await session.flush()
    return code


async def use_login_code(session: AsyncSession, code: str) -> int | None:
    """Spend a login code. Returns the user id, or None for a code that cannot be used.

    One UPDATE, so two requests with the same code cannot both succeed.
    """
    return await session.scalar(
        update(LoginCode)
        .where(
            LoginCode.code_hash == hash_key(code),
            LoginCode.used_at.is_(None),
            LoginCode.expires_at > func.now(),
            LoginCode.user_id.in_(select(User.id).where(User.is_active.is_(True))),
        )
        .values(used_at=func.now())
        .returning(LoginCode.user_id)
    )


async def create_web_session(session: AsyncSession, user_id: int) -> str:
    """Open a session. The returned token cannot be shown again."""
    token = secrets.token_urlsafe(SESSION_TOKEN_RANDOM_BYTES)
    expires_at = datetime.now(UTC) + timedelta(days=SESSION_TTL_DAYS)
    session.add(WebSession(user_id=user_id, token_hash=hash_key(token), expires_at=expires_at))
    await session.flush()
    return token


async def find_session_user(session: AsyncSession, token: str) -> User | None:
    """The user of a session that is valid right now, or None."""
    return await session.scalar(
        select(User)
        .join(WebSession, WebSession.user_id == User.id)
        .where(
            WebSession.token_hash == hash_key(token),
            WebSession.revoked_at.is_(None),
            WebSession.expires_at > func.now(),
            User.is_active.is_(True),
        )
    )


async def revoke_web_session(session: AsyncSession, token: str) -> None:
    await session.execute(
        update(WebSession)
        .where(WebSession.token_hash == hash_key(token), WebSession.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


async def lock_user(session: AsyncSession, user_id: int) -> None:
    """Hold the row of the user until the transaction ends (one limit check at a time)."""
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def _find_identity(
    session: AsyncSession, provider: IdentityProvider, external_id: str
) -> UserIdentity | None:
    return await session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == provider, UserIdentity.external_id == external_id
        )
    )


async def get_or_create_identity_user(
    session: AsyncSession, provider: IdentityProvider, external_id: str, display_name: str
) -> User:
    """The user of a messenger account, created on its first message.

    Never linked by a messenger name: anybody can call themselves like an admin.
    """
    identity = await _find_identity(session, provider, external_id)
    if identity is None:
        try:
            # A savepoint: a parallel first message of the same account may win the insert.
            async with session.begin_nested():
                user = User(name=f"{provider}{IDENTITY_NAME_SEPARATOR}{external_id}")
                session.add(user)
                await session.flush()
                session.add(
                    UserIdentity(
                        user_id=user.id,
                        provider=provider,
                        external_id=external_id,
                        display_name=display_name,
                    )
                )
            return user
        except IntegrityError:
            identity = await _find_identity(session, provider, external_id)
            if identity is None:
                raise
    identity.display_name = display_name
    return (await session.scalars(select(User).where(User.id == identity.user_id))).one()


async def _require_user(session: AsyncSession, name: str) -> User:
    user = await session.scalar(select(User).where(User.name == name))
    if user is None:
        raise ValueError(f"There is no user {name}")
    return user


async def set_user_active(session: AsyncSession, name: str, *, active: bool) -> None:
    """Block or unblock a user. Raises ValueError for an unknown name."""
    (await _require_user(session, name)).is_active = active


async def link_identity(
    session: AsyncSession, provider: IdentityProvider, external_id: str, user_name: str
) -> None:
    """Give a known messenger account to another user. Raises ValueError.

    Only an account that has already written to a bot: a mistyped id links nothing.
    """
    identity = await _find_identity(session, provider, external_id)
    if identity is None:
        raise ValueError(f"No {provider} account {external_id} has written to the bot yet")
    target = await _require_user(session, user_name)
    current = (await session.scalars(select(User).where(User.id == identity.user_id))).one()
    if not current.is_active:
        # Linking would silently lift the block.
        raise ValueError(f"The account is blocked: unblock {current.name} first")
    identity.user_id = target.id


async def list_users(session: AsyncSession) -> list[tuple[User, list[UserIdentity]]]:
    users = await session.scalars(select(User).order_by(User.id))
    identities: dict[int, list[UserIdentity]] = {}
    for identity in await session.scalars(select(UserIdentity).order_by(UserIdentity.id)):
        identities.setdefault(identity.user_id, []).append(identity)
    return [(user, identities.get(user.id, [])) for user in users]
