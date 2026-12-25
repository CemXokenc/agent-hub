from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth import service
from app.modules.auth.models import LoginCode, User, WebSession


async def _user_id(session: AsyncSession) -> int:
    return (await session.scalars(select(User.id))).one()


async def test_a_code_opens_a_session_only_once(session: AsyncSession) -> None:
    code = await service.create_login_code(session, "friend")

    assert await service.use_login_code(session, code) == await _user_id(session)
    assert await service.use_login_code(session, code) is None


async def test_a_wrong_or_expired_code_is_refused(session: AsyncSession) -> None:
    code = await service.create_login_code(session, "friend")
    assert await service.use_login_code(session, "nonsense") is None
    await session.execute(
        update(LoginCode).values(expires_at=datetime.now(UTC) - timedelta(days=1))
    )

    assert await service.use_login_code(session, code) is None


async def test_a_blocked_user_cannot_use_a_code_or_a_session(session: AsyncSession) -> None:
    code = await service.create_login_code(session, "friend")
    token = await service.create_web_session(session, await _user_id(session))
    await session.execute(update(User).values(is_active=False))

    assert await service.use_login_code(session, code) is None
    assert await service.find_session_user(session, token) is None


@pytest.mark.parametrize("column", ["expires_at", "revoked_at"])
async def test_an_ended_session_is_not_valid(session: AsyncSession, column: str) -> None:
    await service.create_login_code(session, "friend")
    token = await service.create_web_session(session, await _user_id(session))
    assert await service.find_session_user(session, token) is not None

    await session.execute(
        update(WebSession).values({column: datetime.now(UTC) - timedelta(days=1)})
    )

    assert await service.find_session_user(session, token) is None


async def test_only_the_hash_of_a_token_is_stored(session: AsyncSession) -> None:
    await service.create_login_code(session, "friend")
    token = await service.create_web_session(session, await _user_id(session))

    stored = (await session.scalars(select(WebSession.token_hash))).one()

    assert stored == service.hash_key(token)


async def test_revoking_ends_that_session_only(session: AsyncSession) -> None:
    await service.create_login_code(session, "friend")
    user_id = await _user_id(session)
    first = await service.create_web_session(session, user_id)
    second = await service.create_web_session(session, user_id)

    await service.revoke_web_session(session, first)

    assert await service.find_session_user(session, first) is None
    assert await service.find_session_user(session, second) is not None
