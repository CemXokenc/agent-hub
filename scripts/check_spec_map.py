"""Compare the (class, spec) -> score column map in the code with the scores in the database.

Usage (from the project root, after some characters are synced):
    uv run python -m scripts.check_spec_map

Read-only. For every (class, active spec) it counts the characters that have a score in each of
`score_spec_0 .. score_spec_3` and checks that the column of the map is the one used most. A line
marked CHECK means the map in app/modules/wow/specs.py is probably wrong for that spec (or the
class has more specs than the map knows). Scores of other specs of a character also count, so a
few foreign hits are normal: only the winning column matters.
"""

import asyncio
import sys

from sqlalchemy import text

from app.core.database import SessionLocal, engine
from app.modules.wow.specs import UnknownClassError, UnknownSpecError, spec_index

QUERY = text(
    """
    SELECT c.class_name, c.active_spec,
           count(*) FILTER (WHERE s.score_spec_0 > 0) AS spec_0,
           count(*) FILTER (WHERE s.score_spec_1 > 0) AS spec_1,
           count(*) FILTER (WHERE s.score_spec_2 > 0) AS spec_2,
           count(*) FILTER (WHERE s.score_spec_3 > 0) AS spec_3
    FROM character_scores s
    JOIN characters c ON c.id = s.character_id
    WHERE c.class_name IS NOT NULL AND c.active_spec IS NOT NULL
    GROUP BY c.class_name, c.active_spec
    ORDER BY c.class_name, c.active_spec
    """
)


async def run() -> int:
    async with SessionLocal() as session:
        rows = (await session.execute(QUERY)).all()
    if not rows:
        print("No scores in the database yet: sync some characters first.")
        return 1

    problems = 0
    for row in rows:
        counts = [row.spec_0, row.spec_1, row.spec_2, row.spec_3]
        winner = counts.index(max(counts))
        try:
            expected = spec_index(row.class_name, row.active_spec)
        except (UnknownClassError, UnknownSpecError):
            verdict, problems = "CHECK (not in the map)", problems + 1
        else:
            if winner == expected:
                verdict = "ok"
            else:
                verdict, problems = f"CHECK (the map says spec_{expected})", problems + 1
        print(
            f"{row.class_name:13} {row.active_spec:14} {counts}  winner: spec_{winner}  {verdict}"
        )
    print(f"\n{problems} spec(s) to check out of {len(rows)}.")
    return 1 if problems else 0


async def main() -> int:
    try:
        return await run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
