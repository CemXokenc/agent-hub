"""Arguments of Telegram commands: `name=value` text without any Telegram."""

import pytest

from app.bots.telegram_bot.args import (
    ArgumentError,
    choice_option,
    int_option,
    parse_arguments,
    text_option,
)

ALLOWED = ("top", "guilds", "class")


def test_pairs_are_read_and_names_are_case_insensitive() -> None:
    assert parse_arguments("top=10 CLASS=mage", ALLOWED) == {"top": "10", "class": "mage"}


def test_no_arguments_is_no_options() -> None:
    assert parse_arguments(None, ALLOWED) == {}
    assert parse_arguments("   ", ALLOWED) == {}


def test_a_value_with_spaces_needs_no_quotes() -> None:
    options = parse_arguments("guilds=Some Guild,none top=5", ALLOWED)

    assert options == {"guilds": "Some Guild,none", "top": "5"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("mage", "Unexpected 'mage'"),  # a word before any name=value
        ("color=red", "Unknown option 'color'. Options: class, guilds, top."),
        ("top=1 top=2", "'top' is given twice"),
        ("top=", "'top' has no value"),
    ],
)
def test_wrong_arguments_are_explained(text: str, message: str) -> None:
    with pytest.raises(ArgumentError, match=message):
        parse_arguments(text, ALLOWED)


def test_int_option() -> None:
    assert int_option({}, "top", default=7, minimum=1, maximum=10) == 7
    assert int_option({"top": "10"}, "top", default=7, minimum=1, maximum=10) == 10
    for bad in ("0", "11", "abc", "1.5"):
        with pytest.raises(ArgumentError, match="whole number from 1 to 10"):
            int_option({"top": bad}, "top", default=7, minimum=1, maximum=10)


def test_choice_option_ignores_case_and_returns_the_listed_spelling() -> None:
    choices = ("all", "dps", "healer")

    assert choice_option({"role": "DPS"}, "role", choices=choices, default="all") == "dps"
    assert choice_option({}, "role", choices=choices, default="all") == "all"
    with pytest.raises(ArgumentError, match="one of: all, dps, healer"):
        choice_option({"role": "bard"}, "role", choices=choices, default="all")


def test_text_option_has_a_length_limit() -> None:
    assert text_option({}, "spec", max_length=5) is None
    assert text_option({"spec": "frost"}, "spec", max_length=5) == "frost"
    with pytest.raises(ArgumentError, match="too long"):
        text_option({"spec": "frostx"}, "spec", max_length=5)
