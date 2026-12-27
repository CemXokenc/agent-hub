"""Print recent turns of the assistant: what was asked and what came of it.

Usage (from the project root):
    uv run python -m scripts.review_chats
    uv run python -m scripts.review_chats --kind text rejected failed --limit 50
"""

import argparse
import asyncio
import json
import sys

from app.core.database import SessionLocal, engine
from app.modules.assistant import service
from app.modules.assistant.constants import REVIEW_DEFAULT_LIMIT, AnswerKind

FAILED = "failed"  # a question without an answer: it is not a stored kind


def render(turn: service.Turn) -> str:
    kind = turn.kind or (FAILED if turn.answer is None else "unknown")
    head = f"{turn.asked_at:%Y-%m-%d %H:%M} UTC | {turn.user} | {turn.channel} | {kind}"
    if turn.model:
        head += f" | {turn.model}"
    lines = [head, f"  Q: {turn.question}"]
    if turn.tool_name:
        args = {key: value for key, value in (turn.tool_args or {}).items() if value}
        lines.append(f"  A: {turn.tool_name} {json.dumps(args, ensure_ascii=False)}")
    elif turn.answer is not None:
        lines.append(f"  A: {turn.answer}")
    if turn.detail:
        lines.append(f"  detail: {turn.detail}")
    return "\n".join(lines)


async def run(args: argparse.Namespace) -> None:
    kinds = [AnswerKind(kind) for kind in args.kind if kind != FAILED]
    async with SessionLocal() as session:
        turns = await service.recent_turns(session, args.limit, kinds, FAILED in args.kind)
    print("\n\n".join(render(turn) for turn in turns) or "No turns.")


def positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


async def main() -> None:
    parser = argparse.ArgumentParser(description="Review the turns of the assistant")
    parser.add_argument(
        "--limit", type=positive, default=REVIEW_DEFAULT_LIMIT, help="newest N turns"
    )
    parser.add_argument(
        "--kind", nargs="+", default=[], choices=[*AnswerKind, FAILED], help="only these"
    )
    args = parser.parse_args()
    try:
        await run(args)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    asyncio.run(main())
