"""The weekly audit of the assistant: a Markdown file with every turn of one week.

A week runs from Monday to Sunday in the local time of the machine (TZ in compose).
"""

import asyncio
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.assistant import service
from app.modules.assistant.constants import FAILED, REPORT_NAME, AnswerKind
from app.modules.assistant.service import Turn

UNKNOWN = "unknown"


@dataclass(frozen=True)
class Week:
    first: date  # Monday

    @property
    def last(self) -> date:
        return self.first + timedelta(days=6)

    def bounds(self) -> tuple[datetime, datetime]:
        """From the first midnight (included) to the one after the week (excluded)."""
        # astimezone() takes the offset of each date, so a week with a clock change is right.
        start, end = (
            datetime.combine(day, time()).astimezone()
            for day in (self.first, self.first + timedelta(weeks=1))
        )
        return start, end


def week_of(day: date) -> Week:
    return Week(day - timedelta(days=day.weekday()))


def previous_week(today: date) -> Week:
    return week_of(today - timedelta(weeks=1))


def _kind(turn: Turn) -> str:
    if turn.answer is None:
        return FAILED
    return turn.kind or UNKNOWN


def _is_problem(turn: Turn) -> bool:
    return _kind(turn) in (FAILED, AnswerKind.REJECTED, AnswerKind.TEXT)


def _quoted(text: str) -> list[str]:
    """An indented code block: the text of a user cannot change the layout of the report."""
    return [f"      {line}" for line in text.splitlines() or [""]]


def _render_turn(number: int, turn: Turn) -> list[str]:
    kind = _kind(turn)
    if kind == FAILED:
        kind = f"{FAILED} ({turn.failure or UNKNOWN})"
    head = f"{turn.asked_at.astimezone():%Y-%m-%d %H:%M} | {turn.user} | {turn.channel} | {kind}"
    lines = [f"### {number}. {head}", ""]
    if turn.model:
        lines.append(f"- Model: {turn.model}, tokens: {turn.tokens or 0}")
    lines += ["- Question:", "", *_quoted(turn.question), ""]
    if turn.tool_name:
        args = {key: value for key, value in (turn.tool_args or {}).items() if value}
        call = f"{turn.tool_name} {json.dumps(args, ensure_ascii=False)}"
        lines += ["- Tool call:", "", *_quoted(call), ""]
    elif turn.answer is not None:
        lines += ["- Answer:", "", *_quoted(turn.answer), ""]
    if turn.detail:
        lines += ["- Detail:", "", *_quoted(turn.detail), ""]
    return lines


def _counts(title: str, values: Iterable[str]) -> str:
    counted = ", ".join(f"{name}: {count}" for name, count in Counter(values).most_common())
    return f"- {title}: {counted or 'none'}"


def render_report(week: Week, turns: Sequence[Turn]) -> str:
    """A summary, the turns that need a look (failed, rejected, text), then all turns."""
    lines = [
        f"# Assistant audit {week.first} - {week.last}",
        "",
        f"- Turns: {len(turns)}, users: {len({turn.user for turn in turns})}, "
        f"tokens: {sum(turn.tokens or 0 for turn in turns)}",
        _counts("Results", (_kind(turn) for turn in turns)),
        _counts(
            "Failure reasons",
            (turn.failure or UNKNOWN for turn in turns if turn.answer is None),
        ),
        _counts("Models", (turn.model for turn in turns if turn.model)),
    ]
    numbered = list(enumerate(turns, start=1))
    for title, chosen in (
        ("Needs a look", [(number, turn) for number, turn in numbered if _is_problem(turn)]),
        ("All turns", numbered),
    ):
        lines += ["", f"## {title}", ""]
        if not chosen:
            lines.append("None.")
        for number, turn in chosen:
            lines += _render_turn(number, turn)
    return "\n".join(lines).rstrip() + "\n"


def _save(directory: Path, week: Week, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / REPORT_NAME.format(first=week.first, last=week.last)
    # A half-written file must not replace a good one.
    draft = path.with_suffix(".tmp")
    draft.write_text(text, encoding="utf-8", newline="\n")
    draft.replace(path)
    return path


async def write_report(
    sessions: async_sessionmaker[AsyncSession], directory: Path, week: Week
) -> Path:
    """Write the report of the week; a report of the same week is replaced."""
    async with sessions() as session:
        turns = await service.turns_between(session, *week.bounds())
    return await asyncio.to_thread(_save, directory, week, render_report(week, turns))
