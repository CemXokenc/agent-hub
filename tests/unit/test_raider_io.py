"""raider.io client tests WITHOUT the real network: httpx.MockTransport serves canned responses."""

import httpx
import pytest

from app.integrations.raider_io import (
    CharacterNotFoundError,
    CharacterPrivateError,
    GuildNotFoundError,
    RaiderIoError,
    RaiderIoGuildRaids,
    fetch_boss_attempts,
    fetch_character,
    fetch_guild,
    fetch_guild_raids,
    fetch_season_cutoffs,
)


def make_client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="https://raider.io/api/v1", transport=handler)


async def test_fetch_guild_ok() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"name": "Grim", "x": 1}))

    async with make_client(transport) as client:
        guild = await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    assert guild.name == "Grim"
    assert guild.members == []  # `members` is optional in the response


async def test_fetch_guild_parses_members() -> None:
    payload = {
        "name": "Grim",
        "members": [
            {
                "rank": 0,
                "character": {
                    "name": "Alice",
                    "realm": "Tarren Mill",
                    "class": "Mage",
                    "active_spec_name": "Frost",
                    "extra": "ignored",
                },
            },
            {"rank": 3, "character": {"name": "Bob", "realm": "Hellscream"}},
        ],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        guild = await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    alice, bob = (member.character for member in guild.members)
    assert (alice.name, alice.realm, alice.class_name, alice.active_spec_name) == (
        "Alice",
        "Tarren Mill",
        "Mage",
        "Frost",
    )
    assert bob.class_name is None  # missing optional fields default to None


async def test_fetch_guild_requests_members_field() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json={"name": "Grim"})

    async with make_client(httpx.MockTransport(handler)) as client:
        await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    assert seen["fields"] == "members"


async def test_fetch_guild_not_found() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(404))

    async with make_client(transport) as client:
        with pytest.raises(GuildNotFoundError):
            await fetch_guild(client, region="eu", realm="x", name="Nope")


async def test_fetch_guild_bad_format() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": True}))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError):
            await fetch_guild(client, region="eu", realm="x", name="Grim")


async def test_fetch_guild_bad_request_hints_at_region_and_realm() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(400))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError, match="check the region and realm"):
            await fetch_guild(client, region="us", realm="galakrond", name="Grim")


# ------------------------------------------------------------ character profile


async def test_fetch_character_with_a_guild() -> None:
    payload = {
        "name": "Mdsl",
        "realm": "Tarren Mill",
        "class": "Demon Hunter",
        "active_spec_name": "Havoc",
        "guild": {"name": "Grim", "realm": "Hellscream", "extra": 1},
        "profile_url": "ignored",
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        profile = await fetch_character(client, region="eu", realm="tarren-mill", name="mdsl")

    assert (profile.name, profile.realm, profile.class_name) == (
        "Mdsl",
        "Tarren Mill",
        "Demon Hunter",
    )
    assert profile.active_spec_name == "Havoc"
    assert profile.guild is not None
    assert (profile.guild.name, profile.guild.realm) == ("Grim", "Hellscream")


@pytest.mark.parametrize(
    "guild_part",
    [{"guild": None}, {}],  # raider.io may send an explicit null, or omit the key entirely
    ids=["explicit-null", "key-missing"],
)
async def test_fetch_character_without_a_guild(guild_part: dict[str, None]) -> None:
    payload = {"name": "Mdsl", "realm": "Tarren Mill", "class": "Mage", **guild_part}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        profile = await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")

    assert profile.guild is None


async def test_fetch_character_asks_for_the_guild_field() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        seen["path"] = request.url.path
        return httpx.Response(200, json={"name": "Mdsl", "realm": "Tarren Mill"})

    async with make_client(httpx.MockTransport(handler)) as client:
        await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")

    assert seen["fields"] == "guild,mythic_plus_scores_by_season:current"
    assert seen["path"].endswith("/characters/profile")


async def test_fetch_character_not_found() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(404))

    async with make_client(transport) as client:
        with pytest.raises(CharacterNotFoundError):
            await fetch_character(client, region="eu", realm="x", name="Nobody")


PRIVATE_PROFILE = {"statusCode": 403, "error": "Forbidden", "message": "Profile is private"}


async def test_fetch_character_private_profile() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(403, json=PRIVATE_PROFILE))

    async with make_client(transport) as client:
        with pytest.raises(CharacterPrivateError, match="Mdsl"):
            await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403, json={"statusCode": 403, "message": "Forbidden"}),
        httpx.Response(403, text="<html>blocked</html>"),
        httpx.Response(403),
    ],
)
async def test_any_other_403_is_an_ordinary_failure(response: httpx.Response) -> None:
    # A block of our client must not be mistaken for a hidden profile.
    transport = httpx.MockTransport(lambda _: response)

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError, match="403") as caught:
            await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")

    assert not isinstance(caught.value, CharacterPrivateError)


async def test_a_private_message_on_a_guild_is_not_special() -> None:
    # Only the character profile knows "private"; other resources keep treating 403 as a failure.
    transport = httpx.MockTransport(lambda _: httpx.Response(403, json=PRIVATE_PROFILE))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError, match="403") as caught:
            await fetch_guild(client, region="eu", realm="tarren-mill", name="Grim")

    assert not isinstance(caught.value, CharacterPrivateError)


async def test_character_private_is_a_raider_io_error() -> None:
    assert issubclass(CharacterPrivateError, RaiderIoError)


async def test_character_not_found_is_a_raider_io_error() -> None:
    # callers that only care about "raider.io failed" can catch the base class
    assert issubclass(CharacterNotFoundError, RaiderIoError)


async def test_fetch_character_bad_format() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"nope": True}))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError):
            await fetch_character(client, region="eu", realm="x", name="Mdsl")


async def test_fetch_character_reads_season_scores() -> None:
    """The shape of a real raider.io answer (shortened)."""
    scores = {"all": 4143.3, "dps": 0, "healer": 0, "tank": 4143.3, "spec_2": 4143.3}
    payload = {
        "name": "Kodidru",
        "realm": "Tarren Mill",
        "mythic_plus_scores_by_season": [
            {"season": "season-mn-2", "scores": scores, "segments": {}}
        ],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        result = await fetch_character(client, region="eu", realm="tarren-mill", name="Kodidru")

    [season] = result.mythic_plus_scores_by_season
    assert season.season == "season-mn-2"
    assert (season.scores.score_all, season.scores.score_spec_2) == (4143.3, 4143.3)


async def test_fetch_season_cutoffs_reads_the_overall_values() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {
            "cutoffs": {
                "p999": {"all": {"quantileMinValue": 3157.5, "quantile": 0.999}, "horde": {}},
                "p990": {"all": {"quantileMinValue": 2800.0}},
            }
        }
        return httpx.Response(200, json=body)

    async with make_client(httpx.MockTransport(handler)) as client:
        value = await fetch_season_cutoffs(client, season="season-mn-2", region="eu")

    assert (value.top_0_1_percent, value.top_1_percent) == (3157.5, 2800.0)
    assert seen[0].url.path.endswith("/mythic-plus/season-cutoffs")
    assert dict(seen[0].url.params) == {"season": "season-mn-2", "region": "eu"}


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(500),
        httpx.Response(200, json={"cutoffs": {}}),
        httpx.Response(200, json={"cutoffs": {"p999": {"all": {"quantileMinValue": 1}}}}),
        httpx.Response(200, text="<html>"),
    ],
)
async def test_fetch_season_cutoffs_failures_are_raider_io_errors(response: httpx.Response) -> None:
    async with make_client(httpx.MockTransport(lambda _: response)) as client:
        with pytest.raises(RaiderIoError):
            await fetch_season_cutoffs(client, season="season-mn-2", region="eu")


async def test_fetch_guild_raids_reads_progress_and_ranks() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {
            "name": "Grim",
            "realm": "Hellscream",
            "raid_progression": {"tier-mn-1": {"summary": "3/9 H", "total_bosses": 9}},
            "raid_rankings": {
                "tier-mn-1": {"heroic": {"world": 120, "region": 20}, "mythic": {"world": 0}}
            },
        }
        return httpx.Response(200, json=body)

    async with make_client(httpx.MockTransport(handler)) as client:
        raids = await fetch_guild_raids(
            client, region="eu", realm="hellscream", name="Grim", raids=["old", "tier-mn-1"]
        )

    assert raids.raid_progression["tier-mn-1"].summary == "3/9 H"
    assert raids.raid_rankings["tier-mn-1"]["heroic"].world == 120
    assert seen[0].url.params["fields"] == (
        "raid_rankings:old:tier-mn-1,raid_progression:old:tier-mn-1"
    )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json={"name": "Grim", "raid_progression": {}}),  # no rankings
    ],
)
async def test_fetch_guild_raids_failures(response: httpx.Response) -> None:
    async with make_client(httpx.MockTransport(lambda _: response)) as client:
        with pytest.raises(RaiderIoError):
            await fetch_guild_raids(
                client, region="eu", realm="hellscream", name="Grim", raids=["tier-mn-1"]
            )


async def test_fetch_guild_raids_lists_kills_in_the_same_request() -> None:
    seen: list[httpx.Request] = []
    body: dict[str, object] = {"name": "Grim", "raid_progression": {}, "raid_rankings": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=body)

    async with make_client(httpx.MockTransport(handler)) as client:

        async def fetch() -> RaiderIoGuildRaids:
            return await fetch_guild_raids(
                client,
                region="eu",
                realm="pvp",
                name="Grim",
                raids=["r"],
                kills_of=("r", "normal"),
            )

        with pytest.raises(RaiderIoError):  # the field is missing from the answer
            await fetch()
        body["raid_encounters"] = [{"name": "A", "defeatedAt": "2026-12-27T23:22:52.000Z"}]
        found = await fetch()

    assert [kill.name for kill in found.raid_encounters or []] == ["A"]
    assert seen[0].url.params["fields"].endswith(",raid_encounters:r:normal")


async def test_fetch_boss_attempts_reads_one_percent_per_pull() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        attempts = [{"overallPercent": 55.5}, {"overallPercent": None}, {"other": 1}]
        return httpx.Response(200, json={"attempts": attempts})

    async with make_client(httpx.MockTransport(handler)) as client:
        percents = await fetch_boss_attempts(
            client, raid="tier-mn-1", difficulty="mythic", region="eu", realm="x", guild="Grim"
        )

    assert percents == [55.5, None, None]
    assert dict(seen[0].url.params) == {
        "raid": "tier-mn-1",
        "boss": "latest",
        "difficulty": "mythic",
        "region": "eu",
        "realm": "x",
        "guild": "Grim",
        "period": "until_kill",
    }
