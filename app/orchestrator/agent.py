"""One agent, one model call per turn.

The model only picks a tool and its arguments. The tools are output functions of Pydantic AI:
calling one ends the run, so the model never sees the data and cannot comment on it. Without a
fitting tool the model answers in text.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic_ai import Agent, RunContext, ToolOutput
from pydantic_ai.capabilities import PrepareOutputTools
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import UsageLimits

from app.modules.assistant.constants import Channel
from app.orchestrator.constants import (
    LLM_TEMPERATURE,
    MAX_OUTPUT_TOKENS,
    MAX_PROMPT_CHARS,
    MODEL_REQUESTS_PER_TURN,
)
from app.orchestrator.llm import is_bad_tool_call
from app.orchestrator.modules import AssistantModule, ToolArgumentError
from app.orchestrator.modules.wow import WOW_MODULE

MODULES: tuple[AssistantModule, ...] = (WOW_MODULE,)

BASE_INSTRUCTIONS = """You are a personal assistant. The user writes in Ukrainian or English.
If a tool fits the message, call exactly one tool. Set only the arguments the user asked for.
If the message refines your previous call (e.g. "only tanks", "top 5"), call the tool again with all
the earlier arguments and the change; a new question starts without them.
Example: after a call with class_names ["Druid"], "and the healers?" is class_names ["Druid"]
and roles ["healer"].
Never drop a condition of the request. If the arguments cannot express a part of it (another filter
or sorting, a past Mythic+ season, Classic, a realm), do not call a tool: say in the user's
language, in one or two sentences, what you cannot do, and where to read what you can.
If asked why you cannot, answer only that the assistant does not support it yet.
Give no other reason and never say what data exists or is missing: you do not know it.
A question about your previous answer ("why?", "what does it mean?") or about you is answered in
text, without a tool.
If you cannot tell what is asked, ask briefly.
In a text answer never state game data (rankings, results, numbers): you do not know it."""

_BOT_HELP = "The user is in a messenger: what you can do is listed in the /help command."
# Where "what you can do" is written down differs per channel.
CHANNEL_INSTRUCTIONS: dict[Channel, str] = {
    Channel.WEB: 'What you can do is listed in "How to use" on this page.',
    Channel.TELEGRAM: _BOT_HELP,
    Channel.DISCORD: _BOT_HELP,
}

PROMPT_TOO_LONG = f"The message is too long (at most {MAX_PROMPT_CHARS} characters)."
NOT_UNDERSTOOD = "I could not understand the request. Please say it in other words."


@dataclass(frozen=True)
class ToolCall:
    request: Any  # a request dataclass of the module, e.g. RankRequest


@dataclass(frozen=True)
class TextReply:
    text: str


@dataclass(frozen=True)
class Rejected:
    reason: str  # our own sentence for the user
    detail: str = field(default="", compare=False)  # what the provider or library said


@dataclass(frozen=True)
class TurnResult:
    outcome: ToolCall | TextReply | Rejected
    input_tokens: int = 0
    output_tokens: int = 0
    model: str | None = None  # the model that answered


def instructions_for(modules: Sequence[AssistantModule]) -> str:
    sections = "\n".join(f"- {module.name}: {module.description}" for module in modules)
    return f"{BASE_INSTRUCTIONS}\nModules:\n{sections}"


def _require_args(
    modules: Sequence[AssistantModule],
) -> PrepareOutputTools[Channel]:
    """Add `required_args` of the modules to the schemas the model sees."""
    required = {name: args for module in modules for name, args in module.required_args.items()}

    async def prepare(
        ctx: RunContext[Channel], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        prepared = []
        for tool in tool_defs:
            if names := required.get(tool.name):
                schema = tool.parameters_json_schema
                listed = [*schema.get("required", ()), *names]
                tool = replace(tool, parameters_json_schema={**schema, "required": listed})
            prepared.append(tool)
        return prepared

    return PrepareOutputTools(prepare)


def build_agent(
    model: Model,
    modules: Sequence[AssistantModule] = MODULES,
    *,
    max_tokens: int = MAX_OUTPUT_TOKENS,
) -> Agent[Channel, Any]:
    common = instructions_for(modules)

    def instructions(ctx: RunContext[Channel]) -> str:
        # One text, so the provider gets one system message.
        return f"{common}\n{CHANNEL_INSTRUCTIONS[ctx.deps]}"

    outputs: list[Any] = [
        # strict=False: not every OpenAI-compatible provider accepts strict schemas.
        ToolOutput(tool, name=tool.__name__, strict=False)
        for module in modules
        for tool in module.tools
    ]
    return Agent(
        model,
        output_type=[*outputs, str],
        deps_type=Channel,
        instructions=instructions,
        model_settings=ModelSettings(temperature=LLM_TEMPERATURE, max_tokens=max_tokens),
        retries=0,  # a second model call costs quota: tell the user instead
        end_strategy="early",  # if the model calls two tools, only the first one counts
        capabilities=[_require_args(modules)],
    )


async def run_turn(
    agent: Agent[Channel, Any],
    prompt: str,
    history: Sequence[ModelMessage] = (),
    *,
    channel: Channel,
) -> TurnResult:
    """Errors of the provider (HTTP, timeout) are not caught: the caller decides what to do."""
    prompt = prompt.strip()
    if len(prompt) > MAX_PROMPT_CHARS:
        return TurnResult(Rejected(PROMPT_TOO_LONG))
    try:
        result = await agent.run(
            prompt,
            message_history=list(history),
            deps=channel,
            usage_limits=UsageLimits(request_limit=MODEL_REQUESTS_PER_TURN),
        )
    except ToolArgumentError as error:
        return TurnResult(Rejected(str(error)))
    except UnexpectedModelBehavior as error:  # wrong argument types, unknown tool, no answer
        return TurnResult(Rejected(NOT_UNDERSTOOD, str(error)))
    except ModelHTTPError as error:
        if not is_bad_tool_call(error):
            raise
        return TurnResult(Rejected(NOT_UNDERSTOOD, str(error)))
    output = result.output
    outcome = TextReply(output) if isinstance(output, str) else ToolCall(output)
    usage = result.usage
    return TurnResult(outcome, usage.input_tokens, usage.output_tokens, result.response.model_name)
