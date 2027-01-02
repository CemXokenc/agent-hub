"""The fallback chain over the real OpenAI client; the providers are faked at the HTTP level."""

import json
from collections.abc import Callable
from functools import partial
from typing import Any

import httpx2
import pytest
from openai import AsyncOpenAI
from pydantic_ai.exceptions import FallbackExceptionGroup

from app.modules.assistant.constants import Channel
from app.orchestrator import llm
from app.orchestrator.agent import NOT_UNDERSTOOD, Rejected, TextReply, build_agent, run_turn
from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import (
    CLOUDFLARE_MODEL,
    DEFAULT_LLM_BASE_URL,
    MAX_OUTPUT_TOKENS,
    QWEN_MAX_OUTPUT_TOKENS,
    QWEN_MODEL,
)

Handler = Callable[[httpx2.Request], httpx2.Response]


def settings(**values: Any) -> OrchestratorSettings:
    defaults: dict[str, Any] = {
        "llm_api_key": "key",
        "llm_base_url": DEFAULT_LLM_BASE_URL,
        "llm_model": "main",
        "llm_backup_model": "backup",
        "cloudflare_account_id": "account",
        "cloudflare_api_token": "token",
    }
    return OrchestratorSettings(_env_file=None, **{**defaults, **values})


def fake_providers(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> None:
    http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    monkeypatch.setattr(llm, "AsyncOpenAI", partial(AsyncOpenAI, http_client=http_client))


def answer(model: str) -> httpx2.Response:
    choice = {
        "index": 0,
        "finish_reason": "stop",
        "message": {"role": "assistant", "content": "hi"},
    }
    return httpx2.Response(
        200,
        json={
            "id": "1",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [choice],
        },
    )


def model_of(request: httpx2.Request) -> str:
    return str(json.loads(request.content)["model"])


async def test_the_next_provider_answers_after_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        asked.append(model_of(request))
        return httpx2.Response(429) if len(asked) == 1 else answer(asked[-1])

    fake_providers(monkeypatch, handler)

    result = await run_turn(
        build_agent(llm.build_model_chain(settings())), "hello", channel=Channel.WEB
    )

    assert asked == ["main", CLOUDFLARE_MODEL]
    assert result.outcome == TextReply("hi")
    assert result.model == CLOUDFLARE_MODEL


async def test_without_a_cloudflare_key_it_is_skipped_and_nothing_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        asked.append(model_of(request))
        return httpx2.Response(500)

    fake_providers(monkeypatch, handler)
    chain = llm.build_model_chain(settings(cloudflare_api_token=None))

    with pytest.raises(FallbackExceptionGroup):
        await run_turn(build_agent(chain), "hello", channel=Channel.WEB)

    assert asked == ["main", QWEN_MODEL, "backup"]


async def test_a_bad_tool_call_does_not_fall_back(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        asked.append(model_of(request))
        return httpx2.Response(400, json={"error": {"code": "tool_use_failed", "message": "x"}})

    fake_providers(monkeypatch, handler)

    result = await run_turn(
        build_agent(llm.build_model_chain(settings())), "hello", channel=Channel.WEB
    )

    assert asked == ["main"]
    assert result.outcome == Rejected(NOT_UNDERSTOOD)


def test_another_base_url_has_no_cloud_fallback() -> None:
    model = llm.build_model_chain(settings(llm_base_url="http://127.0.0.1:11434/v1"))

    assert model.model_name == "main"


async def test_only_qwen_is_asked_for_less_output(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: dict[str, int] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        limits[model_of(request)] = json.loads(request.content)["max_completion_tokens"]
        return httpx2.Response(429)

    fake_providers(monkeypatch, handler)

    with pytest.raises(FallbackExceptionGroup):
        await run_turn(build_agent(llm.build_model_chain(settings())), "hello", channel=Channel.WEB)

    assert limits == {
        "main": MAX_OUTPUT_TOKENS,
        CLOUDFLARE_MODEL: MAX_OUTPUT_TOKENS,
        QWEN_MODEL: QWEN_MAX_OUTPUT_TOKENS,
        "backup": MAX_OUTPUT_TOKENS,
    }
