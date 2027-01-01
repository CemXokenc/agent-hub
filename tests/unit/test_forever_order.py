"""The order of the Forever table, on the owner's 20 example guilds."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.wow.forever import order_key

START = datetime(2026, 12, 10, tzinfo=UTC)

# Per raid (HS, BD, Ony): kills and the order of reaching them (smaller is earlier).
EXPECTED = [
    ("Echo", (13, 20), (0, None), (0, None)),
    ("Alpha", (13, 50), (9, 40), (1, 900)),
    ("Delta", (13, 90), (8, 300), (0, None)),
    ("Bravo", (13, 322), (8, 122), (1, 2622)),
    ("Charlie", (13, 400), (8, 60), (1, 100)),
    ("Golf", (12, 450), (7, 300), (1, 500)),
    ("Foxtrot", (12, 500), (8, 200), (0, None)),
    ("India", (11, 700), (7, 600), (1, 700)),
    ("Hotel", (11, 800), (8, 500), (0, None)),
    ("Lima", (10, 550), (7, 800), (1, 400)),
    ("Kilo", (10, 600), (8, 650), (0, None)),
    ("Juliett", (10, 900), (8, 700), (1, 1500)),
    ("Mike", (9, 1000), (9, 100), (1, 300)),
    ("November", (7, 2000), (5, 900), (1, 1000)),
    ("Oscar", (7, 2000), (5, 950), (1, 200)),
    ("Papa", (7, None), (5, 300), (1, 100)),
    ("Quebec", (0, None), (9, 80), (0, None)),
    ("Romeo", (0, None), (7, 400), (0, None)),
    ("Sierra", (0, None), (1, 8000), (0, None)),
    ("Tango", (0, None), (0, None), (1, 5000)),
]


def test_raids_are_compared_one_by_one_kills_before_time() -> None:
    def key(row: Any) -> Any:
        name, *raids = row
        reached = [None if at is None else START + timedelta(minutes=at) for _, at in raids]
        return order_key([killed for killed, _ in raids], reached, name)

    assert sorted(reversed(EXPECTED), key=key) == EXPECTED
