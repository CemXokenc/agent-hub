from app.modules.wow.raider_io_links import character_url, forever_guild_url, guild_url


def test_the_pages_of_a_guild_and_a_character() -> None:
    assert guild_url("eu", "tarren-mill", "Grim") == "https://raider.io/guilds/eu/tarren-mill/Grim"
    assert character_url("us", "illidan", "Aaa") == "https://raider.io/characters/us/illidan/Aaa"


def test_nothing_in_a_name_can_break_the_link() -> None:
    url = guild_url("eu", "pozzo-dell'eternità", "Big (Bad)/Guild")

    assert url.endswith("/pozzo-dell%27eternit%C3%A0/Big%20%28Bad%29%2FGuild")


def test_forever_guild_link_uses_the_forever_site_and_the_ruleset() -> None:
    assert (
        forever_guild_url("eu", "pvp-rp", "A B")
        == "https://forever.raiderio.com/guilds/eu/pvp-rp/A%20B"
    )
