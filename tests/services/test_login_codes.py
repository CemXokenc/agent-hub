"""One-time login codes and the invite script."""

import argparse
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.auth import service
from app.modules.auth.constants import LOGIN_CODE_TTL_MINUTES, USER_NAME_MAX_LENGTH
from app.modules.auth.models import LoginCode, User
from scripts import invite


async def test_only_the_hash_of_a_code_is_stored(session: AsyncSession) -> None:
    before = datetime.now(UTC)
    code = await service.create_login_code(session, " friend ")
    await session.commit()

    user = (await session.scalars(select(User))).one()
    stored = (await session.scalars(select(LoginCode))).one()
    ttl = timedelta(minutes=LOGIN_CODE_TTL_MINUTES)
    assert (user.name, user.is_admin, stored.user_id) == ("friend", False, user.id)
    assert stored.code_hash == service.hash_key(code) != code
    assert stored.used_at is None
    assert before + ttl <= stored.expires_at <= datetime.now(UTC) + ttl


async def test_an_existing_user_gets_new_codes_and_keeps_the_admin_flag(
    session: AsyncSession,
) -> None:
    await service.create_api_key(session, "owner")
    first = await service.create_login_code(session, "owner", admin=True)
    second = await service.create_login_code(session, "owner")
    await session.commit()

    user = (await session.scalars(select(User))).one()
    assert user.is_admin
    assert first != second
    assert len((await session.scalars(select(LoginCode))).all()) == 2


@pytest.mark.parametrize("name", ["  ", "x" * (USER_NAME_MAX_LENGTH + 1)])
async def test_a_bad_name_is_refused(session: AsyncSession, name: str) -> None:
    with pytest.raises(ValueError, match="characters"):
        await service.create_login_code(session, name)


async def test_a_blocked_user_gets_no_code(session: AsyncSession) -> None:
    session.add(User(name="blocked", is_active=False))
    await session.commit()

    with pytest.raises(ValueError, match="blocked"):
        await service.create_login_code(session, "blocked")


async def test_the_script_commits_and_prints_the_code(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(invite, "SessionLocal", session_factory)

    assert await invite.run(argparse.Namespace(name="friend", admin=False)) == 0

    code = capsys.readouterr().out.strip().splitlines()[-1]
    async with session_factory() as session:
        stored = (await session.scalars(select(LoginCode))).one()
    assert stored.code_hash == service.hash_key(code)


async def test_the_script_reports_a_refusal(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(invite, "SessionLocal", session_factory)

    assert await invite.run(argparse.Namespace(name=" ", admin=False)) == 1

    assert capsys.readouterr().out == ""
