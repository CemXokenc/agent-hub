"""The agent against a fake model: no network, no real LLM."""

from typing import Any

import pytest
from pydantic_ai import models
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.modules.assistant.constants import Channel
from app.modules.wow.raids import RAIDS
from app.orchestrator.agent import (
    NOT_UNDERSTOOD,
    PROMPT_TOO_LONG,
    Rejected,
    TextReply,
    ToolCall,
    build_agent,
    run_turn,
)
from app.orchestrator.constants import MAX_PROMPT_CHARS
from app.orchestrator.modules.wow import (
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
)


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)


class FakeModel:
    """Answers every request with the same parts and remembers what it was offered."""

    def __init__(self, *parts: TextPart | ToolCallPart) -> None:
        self.parts = list(parts)
        self.calls: list[AgentInfo] = []
        self.model = FunctionModel(self._respond)

    def _respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.calls.append(info)
        return ModelResponse(parts=self.parts)


def tool(name: str, **arguments: Any) -> ToolCallPart:
    return ToolCallPart(name, arguments)


async def test_the_tools_and_the_modules_are_offered() -> None:
    fake = FakeModel(TextPart("hi"))

    await run_turn(build_agent(fake.model), "hi", channel=Channel.WEB)

    info = fake.calls[0]
    assert [item.name for item in info.output_tools] == [
        "wow_guilds",
        "wow_rank",
        "wow_tournament",
        "wow_uwf",
        "wow_cutoffs",
    ]
    assert info.allow_text_output
    assert "World of Warcraft" in (info.instructions or "")


async def test_every_argument_may_be_null() -> None:
    """Models send null for "not set"; Groq checks it against the schema and refuses the call."""
    fake = FakeModel(TextPart("hi"))

    await run_turn(build_agent(fake.model), "hi", channel=Channel.WEB)

    for offered in fake.calls[0].output_tools:
        for name, schema in offered.parameters_json_schema["properties"].items():
            assert {"type": "null"} in schema.get("anyOf", []), f"{offered.name}.{name}"


async def test_the_raid_is_an_enum_of_the_known_slugs() -> None:
    fake = FakeModel(TextPart("hi"))

    await run_turn(build_agent(fake.model), "hi", channel=Channel.WEB)

    guilds = next(item for item in fake.calls[0].output_tools if item.name == "wow_guilds")
    raid = guilds.parameters_json_schema["properties"]["raid"]
    assert {"type": "string", "enum": [item.slug for item in RAIDS]} in raid["anyOf"]


@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("wow_rank", ["include_guildless", "class_names", "guilds"], RankRequest()),
        ("wow_tournament", ["tournament_format"], TournamentRequest()),
        ("wow_uwf", ["view", "expansion", "season"], UwfRequest()),
    ],
)
async def test_null_means_the_default(name: str, arguments: list[str], expected: Any) -> None:
    fake = FakeModel(tool(name, **dict.fromkeys(arguments)))

    result = await run_turn(build_agent(fake.model), "топ", channel=Channel.WEB)

    assert result.outcome == ToolCall(expected)


async def test_a_tool_call_ends_the_turn_after_one_model_call() -> None:
    fake = FakeModel(tool("wow_rank", class_names=["Mage"]))

    result = await run_turn(build_agent(fake.model), "топ магів", channel=Channel.WEB)

    assert result.outcome == ToolCall(RankRequest(class_names=("Mage",)))
    assert len(fake.calls) == 1
    assert result.input_tokens > 0


async def test_only_the_first_of_two_tool_calls_counts() -> None:
    fake = FakeModel(tool("wow_guilds"), tool("wow_rank"))

    result = await run_turn(build_agent(fake.model), "все", channel=Channel.WEB)

    assert result.outcome == ToolCall(GuildsRequest())


async def test_text_answer() -> None:
    fake = FakeModel(TextPart("Привіт!"))

    result = await run_turn(build_agent(fake.model), "привіт", channel=Channel.WEB)

    assert result.outcome == TextReply("Привіт!")


async def test_wrong_value_is_explained_without_a_second_call() -> None:
    fake = FakeModel(tool("wow_guilds", raid="Karazhan"))

    result = await run_turn(build_agent(fake.model), "прогрес у Каражані", channel=Channel.WEB)

    assert isinstance(result.outcome, Rejected)
    assert "Unknown raid" in result.outcome.reason
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    "part",
    [tool("wow_uwf", season="second"), tool("wow_delete_everything")],
    ids=["wrong type", "unknown tool"],
)
async def test_a_broken_tool_call_is_rejected_without_a_second_call(part: ToolCallPart) -> None:
    fake = FakeModel(part)

    result = await run_turn(build_agent(fake.model), "щось", channel=Channel.WEB)

    assert result.outcome == Rejected(NOT_UNDERSTOOD)
    assert len(fake.calls) == 1


async def test_a_too_long_message_does_not_reach_the_model() -> None:
    fake = FakeModel(TextPart("hi"))

    result = await run_turn(
        build_agent(fake.model), "a" * (MAX_PROMPT_CHARS + 1), channel=Channel.WEB
    )

    assert result.outcome == Rejected(PROMPT_TOO_LONG)
    assert fake.calls == []


async def test_provider_errors_reach_the_caller() -> None:
    def fail(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(429, "fake")

    with pytest.raises(ModelHTTPError):
        await run_turn(build_agent(FunctionModel(fail)), "топ", channel=Channel.WEB)


async def test_the_answer_kind_is_required_from_the_model_but_not_from_the_call() -> None:
    model = FakeModel(tool("wow_rank"))

    result = await run_turn(build_agent(model.model), "топ", channel=Channel.WEB)

    [info] = model.calls
    [rank] = [output for output in info.output_tools if output.name == "wow_rank"]
    assert rank.parameters_json_schema["required"] == ["answer"]
    assert isinstance(result.outcome, ToolCall)


@pytest.mark.parametrize(
    ("channel", "pointer", "other"),
    [
        (Channel.WEB, "How to use", "/help"),
        (Channel.TELEGRAM, "/help", "How to use"),
        (Channel.DISCORD, "/help", "How to use"),
    ],
)
async def test_help_is_pointed_to_where_the_channel_has_it(
    channel: Channel, pointer: str, other: str
) -> None:
    fake = FakeModel(TextPart("hi"))

    await run_turn(build_agent(fake.model), "hi", channel=channel)

    instructions = fake.calls[0].instructions or ""
    assert pointer in instructions
    assert other not in instructions
    assert "World of Warcraft" in instructions  # the instructions of the agent stay
