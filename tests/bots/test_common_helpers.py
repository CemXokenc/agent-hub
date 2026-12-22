"""Helpers shared by the bots: pure functions, no Discord and no API."""

from datetime import UTC, datetime, timedelta

import pytest

from app.bots.common.constants import (
    DISCORD_APPLICATION_ID,
    DISCORD_BOT_INVITE_URL,
    DISCORD_BOT_PERMISSIONS,
)
from app.bots.common.helpers import (
    GuildFilter,
    age_text,
    check_class_and_spec,
    medals_text,
    parse_guilds,
    project_links,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("minutes", "text"),
    [(0, "just now"), (1, "1 min ago"), (59, "59 min ago"), (60, "1 h ago"), (3000, "2 d ago")],
)
def test_age_text(minutes: int, text: str) -> None:
    assert age_text(NOW - timedelta(minutes=minutes), NOW) == text


def test_age_text_of_a_time_in_the_future_is_just_now() -> None:
    assert age_text(NOW + timedelta(minutes=5), NOW) == "just now"


@pytest.mark.parametrize(
    ("text", "names", "guildless"),
    [
        ("all", [], False),
        ("Grim, Zeta", ["Grim", "Zeta"], False),
        ("none", [], True),
        ("ALL, None , Grim", ["Grim"], True),
        (" , ,", [], False),
    ],
)
def test_parse_guilds(text: str, names: list[str], guildless: bool) -> None:
    assert parse_guilds(text) == GuildFilter(names=names, guildless=guildless)


def test_class_and_spec_are_checked_and_the_class_is_made_canonical() -> None:
    assert check_class_and_spec(None, None).class_name is None
    assert check_class_and_spec("death knight", "frost").class_name == "Death Knight"
    assert check_class_and_spec("mage", None).error is None


def test_a_spec_needs_a_class() -> None:
    check = check_class_and_spec(None, "Frost")

    assert check.class_name is None
    assert check.error == "Choose a class to filter by a spec."


def test_an_unknown_spec_lists_the_specs_of_the_class() -> None:
    check = check_class_and_spec("Mage", "Holy")

    assert check.class_name == "Mage"
    assert check.error is not None
    assert "Specs of Mage: Arcane, Fire, Frost." in check.error


def test_an_unknown_class_is_an_error_without_a_hint() -> None:
    check = check_class_and_spec("Jedi", None)

    assert check.class_name is None
    assert check.error is not None
    assert "Specs of" not in check.error


def test_links_that_are_not_set_are_skipped() -> None:
    assert project_links(site="", source="https://src", telegram="", discord="") == [
        ("Source code", "https://src")
    ]
    links = project_links(
        site="https://site",
        source="https://src",
        telegram="https://t.me/x",
        discord="https://d",
    )
    assert links == [
        ("Website", "https://site"),
        ("Source code", "https://src"),
        ("Telegram bot", "https://t.me/x"),
        ("Discord bot", "https://d"),
    ]


def test_the_invite_link_asks_for_the_bot_and_the_slash_commands_scopes() -> None:
    assert (
        f"https://discord.com/oauth2/authorize?client_id={DISCORD_APPLICATION_ID}"
        f"&scope=bot+applications.commands&permissions={DISCORD_BOT_PERMISSIONS}"
    ) == DISCORD_BOT_INVITE_URL
    # View channels, send messages, embed links, add reactions, read message history.
    assert DISCORD_BOT_PERMISSIONS == 1 << 10 | 1 << 11 | 1 << 14 | 1 << 6 | 1 << 16


def test_medals_are_one_line_with_the_zeros_shown() -> None:
    assert medals_text(8, 2, 0) == "🥇 8 · 🥈 2 · 🥉 0"
