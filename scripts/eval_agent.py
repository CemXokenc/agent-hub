"""Run the eval phrases against a real model: `uv run python -m scripts.eval_agent`.

Every phrase is one request of the daily quota of the provider.
"""

import argparse
import asyncio
import sys

from pydantic import ValidationError
from pydantic_ai.exceptions import ModelAPIError

from app.orchestrator.agent import build_agent, run_turn
from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import EVAL_DELAY_SECONDS
from app.orchestrator.llm import build_model
from scripts.eval_cases import CASES, passed


async def evaluate(limit: int, delay: float) -> int:
    try:
        settings = OrchestratorSettings()
    except ValidationError:
        print("Set ORCHESTRATOR_LLM_API_KEY in .env")
        return 1
    agent = build_agent(build_model(settings))
    cases = CASES[:limit]
    print(f"Model: {settings.llm_model} at {settings.llm_base_url}")

    good = 0
    for number, case in enumerate(cases, start=1):
        if number > 1:
            await asyncio.sleep(delay)
        try:
            result = await run_turn(agent, case.phrase)
        except ModelAPIError as error:
            print(f"ERR  {case.phrase}\n     {error}")
            continue
        ok = passed(case, result)
        good += ok
        tokens = f"{result.input_tokens}+{result.output_tokens}"
        print(f"{'OK  ' if ok else 'FAIL'} [{tokens}] {case.phrase}")
        if not ok:
            print(f"     expected: {case.expected or 'a text answer'}\n     got: {result.outcome}")
    print(f"Passed {good} of {len(cases)}")
    return 0 if good == len(cases) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=len(CASES), help="only the first N phrases")
    parser.add_argument("--delay", type=float, default=EVAL_DELAY_SECONDS, help="seconds between")
    args = parser.parse_args()
    sys.exit(asyncio.run(evaluate(args.limit, args.delay)))


if __name__ == "__main__":
    main()
