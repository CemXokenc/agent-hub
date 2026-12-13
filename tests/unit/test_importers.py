import pytest

from app.modules.wow.importers import parse_character_list, parse_guild_list, parse_uwf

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


# -------------------------------------------------------------- character lists

CHARACTERS = (
    "eu Summernight Tarren Mill\r\n"
    "eu Áldaföðr Tarren Mill\r\n"
    "\r\n"
    "# comment\n"
    "eu Yleni Twisting Nether\n"
)


def test_parse_character_list() -> None:
    characters = parse_character_list(CHARACTERS)

    assert [(c.region, c.name, c.realm_slug) for c in characters] == [
        ("eu", "Summernight", "tarren-mill"),  # the realm is everything after the name
        ("eu", "Áldaföðr", "tarren-mill"),  # accents survive, CRLF line endings are fine
        ("eu", "Yleni", "twisting-nether"),
    ]
    assert {c.game_version for c in characters} == {"retail"}


def test_parse_character_list_empty() -> None:
    assert parse_character_list("\n  \n# only a comment\n") == []


@pytest.mark.parametrize("bad_line", ["eu Mdsl", "justoneword", "eu"])
def test_parse_character_list_reports_the_bad_line(bad_line: str) -> None:
    with pytest.raises(ValueError, match="line 2"):
        parse_character_list(f"eu Mdsl Tarren Mill\n{bad_line}\n")


def test_parse_character_list_rejects_an_unknown_version() -> None:
    with pytest.raises(ValueError, match="line 1"):
        parse_character_list("eu Mdsl Tarren Mill", game_version="nonsense")


def test_parse_guild_list_rejects_an_unsupported_region() -> None:
    with pytest.raises(ValueError, match="line 1"):
        parse_guild_list("region=kr&realm=Hellscream&name=Grim")


UWF = """The War Within
Season 2 (Chrome King Gallywix)
Tauren Milfs, Tarren Mill 534 rank, 57 pulls
Thorned Horde, Tarren Mill, 2245 rank, - pulls
Season 3 (Dimensius)
Нехай Щастить, Tarren Mill, 464 rank, 381 pulls    --->    Grim, Hellscream
Midnight
Season 1 (Midnight Falls)
Grim, Hellscream, 9/9 M, 608 rank, 486 pulls
"""


def test_parse_uwf_reads_every_line_variant() -> None:
    no_comma, no_pulls, renamed, progress = parse_uwf(UWF)

    assert (no_comma.guild_name, no_comma.realm, no_comma.world_rank) == (
        "Tauren Milfs",
        "tarren-mill",
        534,
    )
    assert no_pulls.pulls is None
    assert (renamed.renamed_to_name, renamed.renamed_to_realm) == ("Grim", "hellscream")
    assert (progress.expansion, progress.season, progress.boss) == ("Midnight", 1, "Midnight Falls")
    assert (progress.realm, progress.progress, progress.pulls) == ("hellscream", "9/9 M", 486)


@pytest.mark.parametrize(
    "text",
    [
        "Grim, Hellscream, 608 rank, 486 pulls",
        "Midnight\nSeason 1 (X)\nGrim, Hellscream, 608, 486 pulls",
        "Midnight\nSeason one",
    ],
)
def test_parse_uwf_rejects_broken_files(text: str) -> None:
    with pytest.raises(ValueError, match="line"):
        parse_uwf(text)
