"""Free text of the Telegram bot: the assistant and the API are faked, Telegram too."""

import json
from typing import Any

import httpx
import pytest
from aiogram.methods import SendMessage
from pydantic import SecretStr

from app.bots.telegram_bot.answers import UNREADABLE_ANSWER, build_reply
from app.bots.telegram_bot.bot import create_dispatcher
from app.bots.telegram_bot.config import BotSettings
from app.bots.telegram_bot.handlers import (
    ASSISTANT_DOWN,
    TOO_LONG,
    UNKNOWN_COMMAND,
    Assistant,
)
from app.bots.telegram_bot.replies import (
    ASSISTANT_HELP,
    ASSISTANT_NOTICE,
    ASSISTANT_START,
    Reply,
    render_page,
)
from app.clients.api import ApiClient
from app.clients.orchestrator import OrchestratorClient
from app.orchestrator.schemas import ChatResponse
from tests.bots.links import plain
from tests.bots.test_telegram_bot import Harness, keyboard_of, progress, serving

SECRET = "s" * 32


class AssistantHarness(Harness):
    def __init__(self, handler: Any) -> None:
        super().__init__(serving({}))
        http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://assistant"
        )
        api = ApiClient(httpx.AsyncClient(base_url="http://api"))
        assistant = Assistant(OrchestratorClient(http), SecretStr(SECRET))
        self.dispatcher = create_dispatcher(api, self.store, assistant)


def answer(**fields: Any) -> dict[str, Any]:
    return {"conversation_id": 1, "kind": "text", "text": "hi", "show_notice": False, **fields}


def shown(tool: str, args: dict[str, Any], data: Any) -> Reply:
    return build_reply(
        ChatResponse(conversation_id=1, kind="tool", tool=tool, args=args, data=data)
    )


def text_of(reply: Reply) -> str:
    return plain("\n".join(render_page(reply, i) for i in range(len(reply.pages))))


async def test_free_text_is_sent_with_the_secret_and_the_sender() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer(text="<hi>", show_notice=True))

    harness = AssistantHarness(handler)

    await harness.send("  топ магів  ", user_id=77)

    [request] = seen
    assert request.url.path == "/bot/chat"
    assert request.headers["Authorization"] == f"Bearer {SECRET}"
    assert json.loads(request.content) == {
        "message": "топ магів",
        "external_user_id": "77",
        "chat_id": "77",
        "display_name": "Thrall",
    }
    assert harness.texts == ["<b>Assistant</b>\n\n&lt;hi&gt;", ASSISTANT_NOTICE]


async def test_commands_groups_and_long_texts_do_not_reach_the_assistant() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the assistant must not be asked")

    harness = AssistantHarness(handler)

    await harness.send("/nonsense")
    await harness.send("hello", chat_type="supergroup")
    await harness.send("x" * 501)

    assert harness.texts == [UNKNOWN_COMMAND, TOO_LONG]


async def test_start_and_help_tell_about_free_text() -> None:
    harness = AssistantHarness(serving({}))

    await harness.send("/start")
    await harness.send("/help")

    assert harness.texts[0].endswith(ASSISTANT_START)
    assert harness.texts[1].endswith(ASSISTANT_HELP)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(429, json={"detail": "Wait <a minute>."}), "Wait &lt;a minute&gt;."),
        (httpx.Response(403, json={"detail": "Blocked."}), "Blocked."),
        (httpx.Response(503, json={"detail": "No model."}), "No model."),
        (httpx.Response(401, json={"detail": "Unknown bot."}), ASSISTANT_DOWN),
        (httpx.Response(500, text="boom"), ASSISTANT_DOWN),
        (httpx.Response(200, json={"nope": 1}), ASSISTANT_DOWN),
    ],
)
async def test_a_failed_turn_gets_one_sentence(response: httpx.Response, expected: str) -> None:
    harness = AssistantHarness(lambda _: response)

    await harness.send("hello")

    assert harness.texts == [expected]


async def test_a_long_answer_of_the_assistant_has_page_buttons() -> None:
    body = answer(kind="tool", tool="wow_guilds", args={}, data=progress(guilds=45))
    harness = AssistantHarness(serving(body))

    await harness.send("гільдії")
    [sent] = harness.session.of(SendMessage)
    [_, next_button] = keyboard_of(sent)
    await harness.press(next_button)

    assert "Showing 45 of 45" in sent.text


def test_guilds_are_filtered_and_keep_their_places() -> None:
    reply = shown("wow_guilds", {"guilds": ["Guild 2"], "limit": None}, progress(guilds=5))

    assert reply.title == "Guilds · The Raid; guilds: Guild 2"
    assert "3. <b>Guild 2</b>" in text_of(reply)
    assert "Guild 1<" not in text_of(reply)


def ranking(*names: str, total: int = 100) -> dict[str, Any]:
    entry = {
        "region": "eu", "realm_slug": "tarren-mill", "realm_name": "Tarren Mill",
        "class_name": "Mage", "active_spec": "Frost", "guild_name": None,
        "score": 3000, "score_all": 3000, "in_top_cutoff": False,
    }  # fmt: skip
    entries = [{**entry, "name": name} for name in names]
    return {"season": "s", "total": total, "entries": entries, "cutoffs": {"eu": 3500}}


def test_the_ranking_says_what_was_understood_and_what_is_left_out() -> None:
    args = {"class_names": ["Mage"], "roles": ["dps"], "limit": 1}

    text = text_of(shown("wow_rank", args, ranking("Aaa", "Bbb")))

    assert "classes: Mage; roles: dps; top 1" in text
    assert "1 of 100 characters · /rank pages through the whole ranking" in text
    assert "3500" in text
    assert "Bbb" not in text


def test_a_similar_name_is_said_to_be_one() -> None:
    text = text_of(shown("wow_rank", {"character_names": ["Aaaa"]}, ranking("Aaa", total=1)))

    assert "Similar name, not exact" in text
    assert "/rank" not in text


def test_the_cutoffs_and_the_tournament() -> None:
    assert "3500" in text_of(shown("wow_cutoffs", {}, ranking()))
    [player] = ranking("Aaa")["entries"]
    player = {**player, "active_spec": None, "score": 2000}
    data = {
        "season": "s",
        "guild_name": "Фортеця",
        "categories": [{"key": "dps", "entries": [player, {**player, "name": "Bbb"}]}],
    }

    text = text_of(shown("wow_tournament", {"tournament_format": "three_roles", "limit": 1}, data))

    assert "Tank / Healer / DPS, top 1" in text
    assert "1. Aaa - Mage - 2000.0" in text
    assert "Bbb" not in text


def kill(guild: str, rank: int) -> dict[str, Any]:
    return {
        "id": rank, "game_version": "retail", "expansion": "Midnight", "season": 1,
        "boss": "Boss", "guild_name": guild, "region": "eu", "realm_slug": "tarren-mill",
        "realm_name": "Tarren Mill", "progress": "9/9 M", "world_rank": rank, "pulls": None,
        "renamed_to_name": None, "renamed_to_realm_slug": None, "renamed_to_realm_name": None,
    }  # fmt: skip


def test_uwf_views() -> None:
    data = [kill("First", 10), kill("Second", 20)]

    results = shown("wow_uwf", {"view": "results", "expansion": "midnight"}, data)
    one = text_of(shown("wow_uwf", {"view": "stats", "guild": "second"}, data))
    none = text_of(shown("wow_uwf", {"view": "champions", "guild": "Nobody"}, data))

    assert results.separate
    assert "2. <b>Second</b>" in one and "<b>First</b>" not in one
    assert "This guild is not in the medal table." in none


def test_an_answer_out_of_step_with_the_bot_is_a_sentence() -> None:
    assert UNREADABLE_ANSWER in text_of(shown("wow_new", {}, {}))
    assert UNREADABLE_ANSWER in text_of(shown("wow_rank", {}, {"nope": 1}))


def test_the_assistant_settings_are_read_without_the_bot_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://orchestrator:8000")
    monkeypatch.setenv("ORCHESTRATOR_TELEGRAM_BOT_SECRET", SECRET)

    settings = BotSettings(telegram_token="123456:TEST", _env_file=None)

    assert settings.orchestrator_url == "http://orchestrator:8000"
    assert settings.assistant_secret is not None
    assert settings.assistant_secret.get_secret_value() == SECRET


def test_only_the_winner_is_shown() -> None:
    data = ranking("Aaa", "Bbb", total=2)
    data["entries"][1]["score"] = 1000
    args = {"character_names": ["Aaa", "Bbb", "Zzzzz"], "best_only": True}

    text = text_of(shown("wow_rank", args, data))

    assert "<b>Aaa</b>" in text
    assert "<b>Bbb</b>" not in text
    assert "the highest score of 2 characters" in text
    assert "Not in these results: Zzzzz" in text


def test_the_realm_is_said_and_rank_is_not_offered_for_it() -> None:
    args = {"realms": ["tarren-mill"]}

    text = text_of(shown("wow_rank", args, ranking("Aaa")))
    assert "realms: Tarren Mill" in text
    assert "/rank" not in text
    assert "Check the realm name" in text_of(shown("wow_rank", args, ranking(total=0)))
