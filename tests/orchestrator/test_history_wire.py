"""The history as it goes over the network: providers differ in what they accept."""

import json

import httpx2
import pytest
from openai import AsyncOpenAI
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.modules.assistant.constants import Channel
from app.orchestrator.agent import build_agent, run_turn
from app.orchestrator.history import build_history
from tests.orchestrator.test_history import Stored


async def test_no_message_of_the_history_has_null_content() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.extend(json.loads(request.content)["messages"])
        return httpx2.Response(500)

    client = AsyncOpenAI(
        api_key="test",
        base_url="http://model/v1",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    agent = build_agent(OpenAIChatModel("m", provider=OpenAIProvider(openai_client=client)))
    stored = [Stored("user", "q"), Stored("assistant", "summary", "wow_rank", {})]

    with pytest.raises(ModelAPIError):
        await run_turn(agent, "next", build_history(stored), channel=Channel.WEB)

    assert [message["role"] for message in sent] == [
        "system", "user", "assistant", "tool", "user",
    ]  # fmt: skip
    assert all(isinstance(message["content"], str) for message in sent)
