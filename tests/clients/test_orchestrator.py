"""The client of the assistant service over a faked transport."""

import json
from collections.abc import Callable

import httpx
import pytest

from app.clients.orchestrator import OrchestratorClient, OrchestratorError

Handler = Callable[[httpx.Request], httpx.Response]


def client_for(handler: Handler) -> OrchestratorClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://assistant")
    return OrchestratorClient(http)


async def test_chat_sends_the_token_and_the_conversation() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"conversation_id": 7, "kind": "text", "text": "hi"})

    reply = await client_for(handler).chat("secret", "привіт", 7)

    assert reply.text == "hi"
    assert seen[0].headers["Authorization"] == "Bearer secret"
    assert json.loads(seen[0].content) == {"message": "привіт", "conversation_id": 7}


@pytest.mark.parametrize(
    ("response", "status_code", "detail"),
    [
        (httpx.Response(429, json={"detail": "Wait."}), 429, "Wait."),
        (httpx.Response(422, json={"detail": [{"msg": "bad"}]}), 422, None),
        (httpx.Response(500, text="boom"), 500, None),
    ],
)
async def test_an_error_keeps_the_status_and_the_sentence(
    response: httpx.Response, status_code: int, detail: str | None
) -> None:
    with pytest.raises(OrchestratorError) as error:
        await client_for(lambda _: response).chat("token", "hi", None)

    assert (error.value.status_code, error.value.detail) == (status_code, detail)


async def test_an_unreachable_service_or_a_strange_answer_is_an_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    for handler in (refuse, lambda _: httpx.Response(200, json={"nope": 1})):
        with pytest.raises(OrchestratorError) as error:
            await client_for(handler).login("code")
        assert error.value.status_code is None
