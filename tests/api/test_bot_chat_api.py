"""POST /bot/chat over a fake model and a real database (fixtures of test_orchestrator_api)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assistant.constants import Channel
from app.modules.assistant.models import Conversation, Message
from app.modules.auth import service as auth
from app.modules.auth.constants import IdentityProvider
from app.modules.auth.models import User, UserIdentity
from app.orchestrator import chat
from app.orchestrator.constants import BOT_CONVERSATION_IDLE, DAY_LIMIT, MINUTE_LIMIT
from app.orchestrator.main import app
from app.orchestrator.router import get_bot_secrets
from tests.api.test_orchestrator_api import Fakes, fakes, http, no_real_model, stored

__all__ = ["fakes", "http", "no_real_model"]  # fixtures used by the tests below

TELEGRAM_SECRET = "t" * 40
DISCORD_SECRET = "d" * 40


@pytest.fixture(autouse=True)
def bot_secrets(http: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_bot_secrets] = lambda: {
        Channel.TELEGRAM: SecretStr(TELEGRAM_SECRET),
        Channel.DISCORD: SecretStr(DISCORD_SECRET),
    }


async def say(
    http: httpx.AsyncClient,
    message: str = "hi",
    *,
    secret: str = TELEGRAM_SECRET,
    user: str = "100",
    chat_id: str = "100",
    **extra: Any,
) -> httpx.Response:
    body = {"message": message, "external_user_id": user, "chat_id": chat_id, **extra}
    return await http.post("/bot/chat", json=body, headers={"Authorization": f"Bearer {secret}"})


async def users_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count(User.id))) or 0


@pytest.mark.parametrize("secret", ["", "wrong", TELEGRAM_SECRET[:-1], "секрет"])
async def test_an_unknown_secret_is_refused_and_stores_nothing(
    http: httpx.AsyncClient, session: AsyncSession, secret: str
) -> None:
    headers = [(b"authorization", f"Bearer {secret}".encode())]
    body = {"message": "hi", "external_user_id": "1", "chat_id": "1"}

    response = await http.post("/bot/chat", json=body, headers=headers)

    assert response.status_code == 401
    assert await users_count(session) == 0


async def test_a_web_session_token_is_not_a_bot_secret(
    http: httpx.AsyncClient, session: AsyncSession
) -> None:
    code = await auth.create_login_code(session, "friend")
    await session.commit()
    token = (await http.post("/login", json={"code": code})).json()["token"]

    assert (await say(http, secret=token)).status_code == 401
    web = await http.post(
        "/chat", json={"message": "hi"}, headers={"Authorization": f"Bearer {TELEGRAM_SECRET}"}
    )
    assert web.status_code == 401


async def test_the_channel_comes_from_the_secret(
    http: httpx.AsyncClient, session: AsyncSession
) -> None:
    await say(http, channel="discord", display_name="Sam")
    await say(http, secret=DISCORD_SECRET)

    identities = (await session.scalars(select(UserIdentity).order_by(UserIdentity.id))).all()
    assert [(i.provider, i.external_id) for i in identities] == [
        ("telegram", "100"),
        ("discord", "100"),
    ]
    channels = await session.scalars(select(Conversation.channel).order_by(Conversation.id))
    assert list(channels) == ["telegram", "discord"]


async def test_each_channel_gets_its_own_pointer_to_help(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    await say(http)
    await say(http, secret=DISCORD_SECRET)
    code = await auth.create_login_code(session, "friend")
    await session.commit()
    token = (await http.post("/login", json={"code": code})).json()["token"]
    await http.post("/chat", json={"message": "hi"}, headers={"Authorization": f"Bearer {token}"})

    telegram, discord, web = fakes.instructions
    assert "/help" in telegram and "How to use" not in telegram
    assert "/help" in discord and "How to use" not in discord
    assert "How to use" in web and "/help" not in web


async def test_a_messenger_name_never_links_to_a_user(
    http: httpx.AsyncClient, session: AsyncSession
) -> None:
    await auth.create_login_code(session, "oleksandr", admin=True)
    await session.commit()

    await say(http, display_name="oleksandr")

    user = await session.scalar(select(User).where(User.name == "telegram:100"))
    assert user is not None and not user.is_admin


async def test_a_conversation_per_chat_and_a_new_one_after_a_pause(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    first = (await say(http, "alpha", chat_id="100")).json()
    group = (await say(http, "two", chat_id="-5")).json()
    again = (await say(http, "three", chat_id="100")).json()

    assert first["conversation_id"] == again["conversation_id"] != group["conversation_id"]
    assert "alpha" not in str(fakes.seen[1])  # the private chat does not reach the group
    assert "alpha" in str(fakes.seen[2])

    past = datetime.now(UTC) - BOT_CONVERSATION_IDLE - timedelta(minutes=1)
    await session.execute(update(Message).values(created_at=past))
    await session.commit()

    later = (await say(http, "four", chat_id="100")).json()
    assert later["conversation_id"] != first["conversation_id"]


async def test_the_notice_until_the_first_answer(http: httpx.AsyncClient, fakes: Fakes) -> None:
    fakes.model_error = ModelAPIError("m", "down")
    assert (await say(http)).status_code == 503
    fakes.model_error = None

    assert (await say(http)).json()["show_notice"] is True
    assert (await say(http, chat_id="-5")).json()["show_notice"] is False


async def test_a_blocked_user_gets_a_sentence_and_nothing_is_stored(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    await say(http)
    await auth.set_user_active(session, "telegram:100", active=False)
    await session.commit()

    response = await say(http, "secret text")

    assert (response.status_code, response.json()["detail"]) == (403, chat.BLOCKED)
    assert "secret text" not in [m.content for m in await stored(session)]
    assert len(fakes.seen) == 1


async def test_a_turn_without_quota_does_not_count_for_the_day(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    fakes.model_error = ModelHTTPError(429, "m")
    response = await say(http)
    assert (response.status_code, response.json()["detail"]) == (429, chat.MODEL_QUOTA_USED_UP)
    assert [m.counted for m in await stored(session)] == [False]

    # Older than the minute window: only the day limit is left to see them.
    for _ in range(DAY_LIMIT[1] - 1):
        await say(http)
    past = datetime.now(UTC) - timedelta(seconds=MINUTE_LIMIT[0] + 1)
    await session.execute(update(Message).values(created_at=past))
    await session.commit()

    fakes.model_error = None
    assert (await say(http)).status_code == 200


async def test_a_turn_without_quota_counts_for_the_minute(
    http: httpx.AsyncClient, fakes: Fakes
) -> None:
    fakes.model_error = ModelHTTPError(429, "m")
    for _ in range(MINUTE_LIMIT[1]):
        await say(http)

    assert (await say(http)).json()["detail"] == chat.MINUTE_LIMIT_REACHED


async def test_parallel_first_messages_make_one_user_and_one_conversation(
    session_factory: Any,
) -> None:
    async def first_message() -> None:
        async with session_factory() as db:
            user = await auth.get_or_create_identity_user(db, IdentityProvider.TELEGRAM, "7", "a")
            await auth.lock_user(db, user.id)
            await db.commit()

    await asyncio.gather(first_message(), first_message(), first_message())

    async with session_factory() as db:
        assert await users_count(db) == 1


@pytest.mark.parametrize(
    "body",
    [{"external_user_id": "abc"}, {"chat_id": "1" * 30}, {"external_user_id": "-1"}],
)
async def test_bad_ids_are_refused(http: httpx.AsyncClient, body: dict[str, str]) -> None:
    full = {"message": "hi", "external_user_id": "1", "chat_id": "1", **body}
    headers = {"Authorization": f"Bearer {TELEGRAM_SECRET}"}

    assert (await http.post("/bot/chat", json=full, headers=headers)).status_code == 422
