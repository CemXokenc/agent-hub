"""Run the eval phrases against a real model: `uv run python -m scripts.eval_agent`.

Another model: `--model qwen/qwen3.8-27b`, on Workers AI `--cloudflare --model @cf/...`.
Every phrase is one request of the daily quota of the provider.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass
from http import HTTPStatus

from pydantic import ValidationError
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage

from app.modules.assistant.constants import Channel, MessageRole
from app.orchestrator.agent import TextReply, build_agent, run_turn
from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import CLOUDFLARE_MODEL, EVAL_DELAY_SECONDS, MAX_OUTPUT_TOKENS
from app.orchestrator.history import build_history
from app.orchestrator.llm import build_cloudflare_model, build_model
from scripts.eval_cases import CASES, EvalCase, passed, silently_wrong


@dataclass(frozen=True)
class Turn:
    """A message as build_history reads it."""

    role: str
    content: str
    tool_name: str | None = None
    tool_args: dict[str, object] | None = None


def _history(case: EvalCase) -> list[ModelMessage]:
    stored: list[Turn] = []
    for earlier in case.history:
        stored.append(Turn(MessageRole.USER, earlier.question))
        stored.append(Turn(MessageRole.ASSISTANT, earlier.answer, earlier.tool, earlier.args))
    return build_history(stored)


async def evaluate(
    limit: int,
    delay: float,
    only: str,
    cloudflare: bool = False,
    skip: int = 0,
    model_name: str | None = None,
    max_tokens: int = MAX_OUTPUT_TOKENS,
) -> int:
    try:
        settings = OrchestratorSettings()
    except ValidationError:
        print("Set ORCHESTRATOR_LLM_API_KEY in .env")
        return 1
    if cloudflare:
        model = build_cloudflare_model(settings, model_name or CLOUDFLARE_MODEL)
    else:
        if model_name:
            settings = settings.model_copy(update={"llm_model": model_name})
        model = build_model(settings)
    if model is None:
        print("Set ORCHESTRATOR_CLOUDFLARE_ACCOUNT_ID and ORCHESTRATOR_CLOUDFLARE_API_TOKEN")
        return 1
    agent = build_agent(model, max_tokens=max_tokens)
    found = [case for case in CASES if only.casefold() in case.phrase.casefold()]
    cases = found[skip:][:limit]
    if not cases:
        print(f"No phrase contains {only!r}")
        return 1
    print(f"Model: {model.model_name} at {model.base_url}")

    good = wrong = 0
    for number, case in enumerate(cases, start=1):
        if number > 1:
            await asyncio.sleep(delay)
        try:
            result = await run_turn(agent, case.phrase, _history(case), channel=Channel.WEB)
        except ModelAPIError as error:
            print(f"ERR  {case.phrase}\n     {error}")
            if (
                isinstance(error, ModelHTTPError)
                and error.status_code == HTTPStatus.TOO_MANY_REQUESTS
            ):
                done = number - 1
                print(f"Out of quota: passed {good} of {done}, silently wrong: {wrong}")
                print(f"Continue later with --skip {skip + done}")
                return 1
            continue
        ok = passed(case, result)
        good += ok
        wrong += silently_wrong(case, result)
        tokens = f"{result.input_tokens}+{result.output_tokens}"
        print(f"{'OK  ' if ok else 'FAIL'} [{tokens}] {case.phrase}")
        if not ok:
            print(f"     expected: {case.expected or 'a text answer'}\n     got: {result.outcome}")
        elif isinstance(result.outcome, TextReply):
            # Passing only means "text": read it, the text itself is not checked.
            print(f"     text: {result.outcome.text}")
    print(f"Passed {good} of {len(cases)}, silently wrong: {wrong}")
    return 0 if good == len(cases) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=len(CASES), help="only the first N phrases")
    parser.add_argument("--delay", type=float, default=EVAL_DELAY_SECONDS, help="seconds between")
    parser.add_argument("--skip", type=int, default=0, help="leave out the first N phrases")
    parser.add_argument("--only", default="", help="only the phrases that contain this text")
    parser.add_argument(
        "--cloudflare", action="store_true", help="ask the Cloudflare fallback, not the main model"
    )
    parser.add_argument("--model", help="another model of the same provider")
    parser.add_argument(
        "--max-tokens", type=int, default=MAX_OUTPUT_TOKENS, help="output limit of one answer"
    )
    args = parser.parse_args()
    run = evaluate(
        args.limit,
        args.delay,
        args.only,
        args.cloudflare,
        args.skip,
        args.model,
        args.max_tokens,
    )
    sys.exit(asyncio.run(run))


if __name__ == "__main__":
    main()
