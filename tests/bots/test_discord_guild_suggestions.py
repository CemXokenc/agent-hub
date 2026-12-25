"""The guild suggestions of /rank: pure matching and the cache of the guild list."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.bots.discord_bot.constants import AUTOCOMPLETE_LIMIT, CHOICE_MAX_LENGTH
from app.bots.discord_bot.guild_suggestions import GuildOptionsCache, guild_suggestions
from app.clients.api import ApiError
from app.modules.wow.guild_options import GuildOption


def options(*names: str) -> list[GuildOption]:
    return [GuildOption(name, (), None) for name in names]


GUILDS = options("Zeta", "Alpha", "Нехай Щастить")


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        # "none" first, then the order of the list (not the alphabet).
        ("", ["none", "Zeta", "Alpha", "Нехай Щастить"]),
        ("ЩАСТ", ["Нехай Щастить"]),
        ("zeta,al", ["zeta, Alpha"]),
        # A chosen name is not offered again, whatever its case.
        ("ALPHA, none, ", ["ALPHA, none, Zeta", "ALPHA, none, Нехай Щастить"]),
        # A name that is not in the list stays as typed.
        ("Unknown , ze", ["Unknown, Zeta"]),
        ("nothing like this", []),
    ],
)
def test_suggestions_complete_the_last_name(current: str, expected: list[str]) -> None:
    assert guild_suggestions(current, GUILDS) == expected


def test_a_value_longer_than_discord_allows_is_left_out() -> None:
    typed = "x" * (CHOICE_MAX_LENGTH - len(", Fits"))

    assert guild_suggestions(f"{typed}, ", options("Too long", "Fits")) == [
        f"{typed}, none",
        f"{typed}, Fits",
    ]


def test_at_most_as_many_suggestions_as_discord_allows() -> None:
    many = options(*(f"Guild {n}" for n in range(AUTOCOMPLETE_LIMIT + 5)))

    assert len(guild_suggestions("", many)) == AUTOCOMPLETE_LIMIT


def fake_api() -> MagicMock:
    api = MagicMock()
    api.guilds = AsyncMock(return_value=[])
    api.raid_progress = AsyncMock(return_value=MagicMock(entries=[]))
    return api


async def test_the_guild_list_is_asked_again_only_after_the_ttl() -> None:
    api = fake_api()
    now = 0.0
    cache = GuildOptionsCache(api, ttl_seconds=10, clock=lambda: now)

    await cache.get()
    now = 9.0
    await cache.get()
    assert api.guilds.await_count == 1

    now = 10.0
    await cache.get()
    assert api.guilds.await_count == 2


async def test_a_failed_request_is_not_kept() -> None:
    api = fake_api()
    api.guilds.side_effect = [ApiError("down"), []]
    cache = GuildOptionsCache(api)

    with pytest.raises(ApiError):
        await cache.get()
    await cache.get()

    assert api.guilds.await_count == 2
