"""The orchestrator over a fake model, a faked REST API and a real database."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
from pydantic_ai import models
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.api import ApiClient
from app.core.database import get_db
from app.modules.assistant.models import Message
from app.modules.auth import service as auth
from app.orchestrator import chat
from app.orchestrator.agent import build_agent
from app.orchestrator.constants import MAX_PROMPT_CHARS, MINUTE_LIMIT
from app.orchestrator.main import app
from app.orchestrator.router import get_agent, get_api

PER_MINUTE = MINUTE_LIMIT[1]


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)


class Fakes:
    """What the model and the REST API answer, and what they were asked."""

    def __init__(self) -> None:
        self.part: TextPart | ToolCallPart = TextPart("hello")
        self.model_error: Exception | None = None
        self.seen: list[list[ModelMessage]] = []
        self.instructions: list[str] = []
        self.api_answer = httpx.Response(200, json=[])

    def model(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.seen.append(list(messages))
        self.instructions.append(info.instructions or "")
        if self.model_error is not None:
            raise self.model_error
        return ModelResponse(parts=[self.part])

    def api(self, request: httpx.Request) -> httpx.Response:
        return self.api_answer


@pytest.fixture
def fakes() -> Fakes:
    return Fakes()


@pytest_asyncio.fixture
async def http(session: AsyncSession, fakes: Fakes) -> AsyncIterator[httpx.AsyncClient]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield session

    agent = build_agent(FunctionModel(fakes.model))
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fakes.api), base_url="http://api"
    ) as api_client:
        app.dependency_overrides = {
            get_db: override_get_db,
            get_agent: lambda: agent,
            get_api: lambda: ApiClient(api_client),
        }
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
        app.dependency_overrides.clear()


async def log_in(
    http: httpx.AsyncClient, session: AsyncSession, name: str = "friend", *, admin: bool = False
) -> dict[str, str]:
    code = await auth.create_login_code(session, name, admin=admin)
    await session.commit()
    response = await http.post("/login", json={"code": code})
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def ask(
    http: httpx.AsyncClient, headers: dict[str, str], message: str = "hi", **body: Any
) -> httpx.Response:
    return await http.post("/chat", json={"message": message, **body}, headers=headers)


async def stored(session: AsyncSession) -> list[Message]:
    return list((await session.scalars(select(Message).order_by(Message.id))).all())


async def test_a_code_works_once(http: httpx.AsyncClient, session: AsyncSession) -> None:
    code = await auth.create_login_code(session, "friend")
    await session.commit()

    assert (await http.post("/login", json={"code": code})).status_code == 200
    assert (await http.post("/login", json={"code": code})).status_code == 401


async def test_chat_needs_a_session_and_logout_ends_it(
    http: httpx.AsyncClient, session: AsyncSession
) -> None:
    assert (await ask(http, {})).status_code == 401
    headers = await log_in(http, session)
    assert (await ask(http, headers)).status_code == 200

    assert (await http.post("/logout", headers=headers)).status_code == 204

    assert (await ask(http, headers)).status_code == 401


async def test_a_text_answer_is_stored_and_remembered(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    headers = await log_in(http, session)

    first = (await ask(http, headers, "first")).json()
    await ask(http, headers, "second", conversation_id=first["conversation_id"])

    assert (first["kind"], first["text"]) == ("text", "hello")
    assert [m.role for m in await stored(session)] == ["user", "assistant"] * 2
    assert [(m.kind, m.detail) for m in await stored(session)][:2] == [(None, None), ("text", None)]
    history = [str(part.content) for m in fakes.seen[1] for part in m.parts]  # type: ignore[union-attr]
    assert history == ["first", "hello", "second"]


async def test_a_tool_turn_returns_data_and_stores_only_the_call(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    fakes.part = ToolCallPart("wow_uwf", {"view": "stats"})
    headers = await log_in(http, session)

    body = (await ask(http, headers)).json()

    assert (body["kind"], body["tool"], body["data"]) == ("tool", "wow_uwf", [])
    assert body["args"] == {"view": "stats", "expansion": None, "season": None, "guild": None}
    answer = (await stored(session))[1]
    assert answer.tool_name == "wow_uwf"
    assert answer.tool_args == body["args"]
    assert answer.content == '(Shown to the user: wow_uwf {"view": "stats"})'
    assert answer.tokens
    assert answer.model
    assert (answer.kind, answer.detail) == ("tool", None)


@pytest.mark.parametrize(
    ("api_answer", "status", "kind"),
    [
        (httpx.Response(404, json={"detail": "Guild not found"}), 200, "rejected"),
        (httpx.Response(500), 502, None),
    ],
)
async def test_errors_of_the_api(
    http: httpx.AsyncClient,
    session: AsyncSession,
    fakes: Fakes,
    api_answer: httpx.Response,
    status: int,
    kind: str | None,
) -> None:
    fakes.part = ToolCallPart("wow_tournament", {})
    fakes.api_answer = api_answer
    headers = await log_in(http, session)

    response = await ask(http, headers)

    assert response.status_code == status
    assert response.json().get("kind") == kind
    assert (await stored(session))[0].failure == (None if kind else "data")
    if kind:
        answer = (await stored(session))[1]
        assert (answer.kind, answer.tool_name) == (kind, None)
        assert answer.detail is not None
        assert answer.detail.startswith("(Shown to the user: wow_tournament ")


async def test_a_rejected_call_keeps_what_was_wrong(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    fakes.part = ToolCallPart("wow_unknown", {})
    headers = await log_in(http, session)

    assert (await ask(http, headers)).json()["kind"] == "rejected"

    answer = (await stored(session))[1]
    assert answer.kind == "rejected"
    assert answer.detail


@pytest.mark.parametrize(
    ("error", "status", "detail", "failure", "counted"),
    [
        (ModelHTTPError(429, "m"), 429, chat.MODEL_QUOTA_USED_UP, "quota", False),
        (ModelHTTPError(500, "m"), 503, chat.MODEL_UNAVAILABLE, "model", True),
        (ModelAPIError("m", "timeout"), 503, chat.MODEL_UNAVAILABLE, "model", True),
    ],
)
async def test_errors_of_the_model(
    http: httpx.AsyncClient,
    session: AsyncSession,
    fakes: Fakes,
    error: Exception,
    status: int,
    detail: str,
    failure: str,
    counted: bool,
) -> None:
    fakes.model_error = error
    headers = await log_in(http, session)

    response = await ask(http, headers)

    assert (response.status_code, response.json()["detail"]) == (status, detail)
    assert [(m.role, m.failure, m.counted) for m in await stored(session)] == [
        ("user", failure, counted)
    ]


async def test_the_limit_of_a_user_does_not_apply_to_an_admin(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes
) -> None:
    friend = await log_in(http, session)
    admin = await log_in(http, session, "boss", admin=True)

    statuses = [(await ask(http, friend)).status_code for _ in range(PER_MINUTE + 1)]
    calls = len(fakes.seen)

    assert statuses == [200] * PER_MINUTE + [429]
    assert calls == PER_MINUTE  # the refused message never reached the model
    for _ in range(PER_MINUTE + 1):
        assert (await ask(http, admin)).status_code == 200


async def test_parallel_requests_cannot_pass_the_limit(
    session_factory: async_sessionmaker[AsyncSession], fakes: Fakes
) -> None:
    async with session_factory.begin() as setup:
        await auth.create_login_code(setup, "friend")
    agent = build_agent(FunctionModel(fakes.model))

    async def turn(api: ApiClient) -> bool:
        async with session_factory() as db:
            try:
                await chat.take_turn(
                    db, agent, api, user_id=1, is_admin=False, text="hi", conversation_id=None
                )
            except chat.LimitError:
                return False
            return True

    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(*(turn(ApiClient(client)) for _ in range(PER_MINUTE * 2)))

    assert sum(results) == PER_MINUTE


async def test_another_users_conversation_is_not_found(
    http: httpx.AsyncClient, session: AsyncSession
) -> None:
    owner = await log_in(http, session)
    other = await log_in(http, session, "other")
    conversation_id = (await ask(http, owner)).json()["conversation_id"]

    response = await ask(http, other, conversation_id=conversation_id)

    assert response.status_code == 404


@pytest.mark.parametrize("message", ["   ", "x" * (MAX_PROMPT_CHARS + 1)])
async def test_an_empty_or_long_message_is_refused(
    http: httpx.AsyncClient, session: AsyncSession, fakes: Fakes, message: str
) -> None:
    headers = await log_in(http, session)

    assert (await ask(http, headers, message)).status_code == 422
    assert fakes.seen == []


async def test_health(http: httpx.AsyncClient) -> None:
    assert (await http.get("/health")).json() == {"status": "ok"}
