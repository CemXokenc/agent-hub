"""The order of the Forever table, on the owner's 20 example guilds."""

from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.wow.forever import order_key

START = datetime(2026, 12, 10, tzinfo=UTC)

# Per raid (BD, HS, Ony): kills and the order of reaching them (smaller is earlier).
EXPECTED = [
    ("Alpha", (9, 40), (13, 50), (1, 900)),
    ("Quebec", (9, 80), (0, None), (0, None)),
    ("Mike", (9, 100), (9, 1000), (1, 300)),
    ("Charlie", (8, 60), (13, 400), (1, 100)),
    ("Bravo", (8, 122), (13, 322), (1, 2622)),
    ("Foxtrot", (8, 200), (12, 500), (0, None)),
    ("Delta", (8, 300), (13, 90), (0, None)),
    ("Hotel", (8, 500), (11, 800), (0, None)),
    ("Kilo", (8, 650), (10, 600), (0, None)),
    ("Juliett", (8, 700), (10, 900), (1, 1500)),
    ("Golf", (7, 300), (12, 450), (1, 500)),
    ("Romeo", (7, 400), (0, None), (0, None)),
    ("India", (7, 600), (11, 700), (1, 700)),
    ("Lima", (7, 800), (10, 550), (1, 400)),
    ("Papa", (5, 300), (7, None), (1, 100)),
    ("November", (5, 900), (7, 2000), (1, 1000)),
    ("Oscar", (5, 950), (7, 2000), (1, 200)),
    ("Sierra", (1, 8000), (0, None), (0, None)),
    ("Echo", (0, None), (13, 20), (0, None)),
    ("Tango", (0, None), (0, None), (1, 5000)),
]


def test_raids_are_compared_one_by_one_kills_before_time() -> None:
    def key(row: Any) -> Any:
        name, *raids = row
        reached = [None if at is None else START + timedelta(minutes=at) for _, at in raids]
        return order_key([killed for killed, _ in raids], reached, name)

    assert sorted(reversed(EXPECTED), key=key) == EXPECTED
