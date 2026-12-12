import pytest

from app.modules.wow.importers import parse_guild_list

SAMPLE = """\ufeffregion=eu&realm=Tarren Mill&name=Wrong Tactics Folks
region=eu&realm=Tarren Mill&name=Нехай Щастить

# a comment
region=eu&realm=Hellscream&name=Grim
"""


def test_parse_guild_list() -> None:
    guilds = parse_guild_list(SAMPLE)

    assert [(g.region, g.realm_slug, g.name) for g in guilds] == [
        ("eu", "tarren-mill", "Wrong Tactics Folks"),  # realm normalized to a slug
        ("eu", "tarren-mill", "Нехай Щастить"),  # non-latin names survive
        ("eu", "hellscream", "Grim"),
    ]


def test_parse_guild_list_empty() -> None:
    assert parse_guild_list("\n\n   \n") == []


@pytest.mark.parametrize(
    "bad_line",
    ["just some text", "region=eu&realm=Hellscream", "region=eu&realm=Hellscream&name="],
)
def test_parse_guild_list_reports_the_bad_line(bad_line: str) -> None:
    text = f"region=eu&realm=Hellscream&name=Grim\n{bad_line}\n"

    with pytest.raises(ValueError, match="line 2"):
        parse_guild_list(text)


def test_parse_guild_list_defaults_to_retail_and_reads_the_version() -> None:
    guilds = parse_guild_list(
        "region=eu&realm=Hellscream&name=Grim\n"
        "region=eu&realm=Hellscream&name=Other&version=RETAIL\n"
    )

    assert [g.game_version for g in guilds] == ["retail", "retail"]


def test_parse_guild_list_rejects_an_unknown_version() -> None:
    with pytest.raises(ValueError, match="line 1"):
        parse_guild_list("region=eu&realm=Hellscream&name=Grim&version=nonsense")
