# ruff: noqa: RUF001  (Cyrillic names)
"""GET /characters/ranking: filters, the score that is sorted by, the top 0.1% marker."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character
from app.modules.wow.service import get_or_create_season
from tests.ranking_data import add_guild, add_player, add_player_with, set_cutoff


async def seed(session: AsyncSession) -> None:
    await get_or_create_season(session, game_version="retail", slug="season-mn-1")  # older
    fortress = await add_guild(session, "Fortress")
    other = await add_guild(session, "Other")
    await add_player(
        session, "Aaa", guild_id=fortress, class_name="Mage", spec="Frost",
        score_all=3300, score_dps=3300, score_spec_2=3300,
    )  # fmt: skip
    await add_player(
        session, "Bbb", guild_id=fortress, class_name="Priest", spec="Holy",
        score_all=3000, score_healer=3000, score_spec_1=3000,
    )  # fmt: skip
    await add_player(
        session, "Ccc", guild_id=other, class_name="Druid", spec="Guardian",
        score_all=2800, score_tank=2800, score_dps=900, score_spec_2=2800,
    )  # fmt: skip
    await add_player(
        session, "Ddd", guild_id=None, class_name="Warrior", spec="Arms",
        score_all=2500, score_dps=2500, score_spec_0=2500,
    )  # fmt: skip
    await add_player(
        session, "Low", guild_id=fortress, class_name="Rogue", spec="Outlaw",
        score_all=1500, score_dps=1500, score_spec_1=1500,
    )  # fmt: skip
    # A paladin whose overall score is in the top 0.1%, but whose DPS score is modest.
    await add_player(
        session, "Hybrid", guild_id=fortress, class_name="Paladin", spec="Retribution",
        score_all=3250, score_healer=3250, score_dps=2000, score_spec_2=2000,
    )  # fmt: skip
    await add_player(  # an American: no cutoff is stored for us
        session, "Usa", guild_id=None, class_name="Mage", spec="Fire", region="us",
        score_all=3500, score_dps=3500, score_spec_1=3500,
    )  # fmt: skip
    await add_player(  # a score of an older season must never show up in the current one
        session, "Aaa", guild_id=fortress, class_name="Mage", spec="Frost", season="season-mn-1",
        score_all=9000, score_dps=9000,
    )  # fmt: skip
    await set_cutoff(session, "eu", 3200, silver=2800)
    await session.commit()


async def ranking(client: AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get("/characters/ranking", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def names(body: dict[str, Any]) -> list[str]:
    return [entry["name"] for entry in body["entries"]]


async def test_the_overall_ranking_of_the_current_season(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    body = await ranking(client)

    assert body["season"] == "season-mn-2"
    assert body["cutoffs"] == {"eu": 3200.0}  # what the marker is compared with
    assert body["silver_cutoffs"] == {"eu": 2800.0}
    silver = {entry["name"] for entry in body["entries"] if entry["in_silver_cutoff"]}
    assert silver == {"Aaa", "Hybrid", "Bbb", "Ccc"}
    assert names(body) == ["Usa", "Aaa", "Hybrid", "Bbb", "Ccc", "Ddd", "Low"]
    assert body["total"] == 7
    assert body["entries"][1]["score"] == body["entries"][1]["score_all"] == 3300
    top = {entry["name"] for entry in body["entries"] if entry["in_top_cutoff"]}
    assert top == {"Aaa", "Hybrid"}  # Usa: no cutoff of its region is known


async def test_the_marker_is_about_the_overall_score_not_the_shown_one(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    body = await ranking(client, role="dps", guild="fortress", class_name="paladin")

    [hybrid] = body["entries"]
    assert (hybrid["name"], hybrid["score"], hybrid["score_all"]) == ("Hybrid", 2000, 3250)
    assert hybrid["in_top_cutoff"] is True


async def test_roles_and_specs_choose_the_score_to_sort_by(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    healers = await ranking(client, role="healer")
    tanks = await ranking(client, role="tank")
    frost_mages = await ranking(client, class_name="MAGE", spec="frost")
    fire_mages = await ranking(client, class_name="mage", spec="Fire")

    assert [(e["name"], e["score"]) for e in healers["entries"]] == [
        ("Hybrid", 3250),
        ("Bbb", 3000),
    ]
    assert names(tanks) == ["Ccc"]
    assert [(e["name"], e["score"]) for e in frost_mages["entries"]] == [("Aaa", 3300)]
    assert names(fire_mages) == ["Usa"]
    assert tanks["entries"][0]["class_name"] == "Druid"


async def test_guild_filters_ignore_case_and_can_include_guildless(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    fortress = await ranking(client, guild="FORTRESS")
    two = await ranking(client, guild=["fortress", "other"])
    guildless = await ranking(client, guildless="true")
    both = await ranking(client, guild="other", guildless="true")

    assert names(fortress) == ["Aaa", "Hybrid", "Bbb", "Low"]
    assert fortress["entries"][0]["guild_name"] == "Fortress"
    assert "Ccc" in names(two)
    assert names(guildless) == ["Usa", "Ddd"]
    assert guildless["entries"][0]["guild_name"] is None
    assert names(both) == ["Usa", "Ccc", "Ddd"]


async def test_the_list_is_paged_and_total_counts_all_pages(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)
    everyone = names(await ranking(client, limit=50))

    first = await ranking(client, limit=2)
    second = await ranking(client, limit=2, offset=2)
    beyond = await ranking(client, limit=2, offset=1000)

    assert names(first) + names(second) == everyone[:4]
    assert first["total"] == second["total"] == len(everyone)
    # An empty page still knows how long the list is.
    assert (names(beyond), beyond["total"]) == ([], len(everyone))


async def test_missing_characters_are_not_ranked(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)
    await session.execute(
        update(Character).where(Character.name == "Aaa").values(missing_since=Character.created_at)
    )
    await session.commit()

    assert "Aaa" not in names(await ranking(client))


async def test_an_older_season_can_be_asked_for(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    older = await ranking(client, season="season-mn-1")
    missing = await client.get("/characters/ranking", params={"season": "season-x"})

    assert [(e["name"], e["score"]) for e in older["entries"]] == [("Aaa", 9000)]
    assert missing.status_code == 404


async def test_no_scores_yet(client: AsyncClient) -> None:
    body = await ranking(client)

    assert body == {"season": None, "total": 0, "entries": [], "cutoffs": {}, "silver_cutoffs": {}}


async def test_bad_requests(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)
    bad: list[dict[str, Any]] = [
        {"spec": "frost"},  # a spec needs a class
        {"class_name": "mage", "spec": "holy"},  # the class has no such spec
        {"class_name": "jedi"},
        {"role": "bard"},
        {"limit": 51},
        {"offset": -1},
        {"offset": 1_000_001},
    ]

    for params in bad:
        response = await client.get("/characters/ranking", params=params)
        assert response.status_code == 422, params


async def test_renamed_characters_are_not_ranked(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)
    before = await ranking(client)
    await add_player_with(
        session,
        "Oldname-218704530",
        guild_id=None,
        class_name="Mage",
        spec="Frost",
        scores={"score_all": 4999},
    )
    await session.commit()

    after = await ranking(client)

    assert names(after) == names(before)
    assert after["total"] == before["total"]


async def test_the_weekly_gain_is_null_without_an_earlier_snapshot(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)  # every score was written just now, after the last reset

    body = await ranking(client)

    assert {entry["weekly_gain"] for entry in body["entries"]} == {None}


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"class_name": ["Mage", "Warrior"]}, ["Usa", "Aaa", "Ddd"]),
        # a spec narrows its own class only: every mage, but only Arms warriors
        ({"class_name": ["Mage", "Warrior"], "spec": ["Warrior:Arms"]}, ["Usa", "Aaa", "Ddd"]),
        ({"class_name": ["Mage", "Warrior"], "spec": ["Mage:Fire"]}, ["Usa", "Ddd"]),
        ({"role": ["tank", "healer"]}, ["Hybrid", "Bbb", "Ccc"]),
        ({"class_name": ["Mage", "Druid"], "role": ["tank"]}, ["Ccc"]),
        ({"class_name": ["Mage"], "role": ["tank"]}, []),
        ({"class_name": ["Warrior"], "spec": ["Arms"], "role": ["healer"]}, []),
    ],
)
async def test_several_values_of_the_filters(
    client: AsyncClient, session: AsyncSession, params: dict[str, Any], expected: list[str]
) -> None:
    await seed(session)

    assert names(await ranking(client, **params)) == expected


async def test_the_score_is_the_best_of_the_chosen_ones(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    body = await ranking(client, class_name=["Druid", "Paladin"], role=["tank", "dps"])

    assert [(e["name"], e["score"]) for e in body["entries"]] == [("Ccc", 2800), ("Hybrid", 2000)]


@pytest.mark.parametrize(
    "params",
    [
        {"class_name": ["Mage", "Priest"], "spec": ["Frost"]},  # which class?
        {"class_name": ["Mage"], "spec": ["Priest:Holy"]},  # the class is not chosen
        {"spec": ["Mage:Frost"]},
        {"role": ["bard"]},
        {"class_name": ["Mage"] * 51},
    ],
)
async def test_impossible_filters_are_refused(client: AsyncClient, params: dict[str, Any]) -> None:
    response = await client.get("/characters/ranking", params=params)

    assert response.status_code == 422, response.text


async def test_characters_can_be_asked_by_name(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    body = await ranking(client, name=["aaa", "DDD", "Nobody"])

    assert names(body) == ["Aaa", "Ddd"]
    assert body["total"] == 2
    assert names(await ranking(client, name="Zzz")) == []


async def test_a_similar_or_cyrillic_name_is_found(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    assert names(await ranking(client, name="Hybryd")) == ["Hybrid"]
    assert names(await ranking(client, name="Гібрід")) == ["Hybrid"]  # "gybrid": one letter differs
    assert names(await ranking(client, name="Уса")) == ["Usa"]


async def test_an_exact_name_does_not_hide_the_other_one(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    assert names(await ranking(client, name=["aaa", "Уса"])) == ["Usa", "Aaa"]


async def test_too_many_names_are_refused(client: AsyncClient) -> None:
    response = await client.get("/characters/ranking", params={"name": ["a"] * 6})

    assert response.status_code == 422


async def test_the_best_of_every_class(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    body = await ranking(client, best_per_class=True)

    # Usa (3500) beats Aaa among the mages; every other class has one player.
    assert names(body) == ["Usa", "Hybrid", "Bbb", "Ccc", "Ddd", "Low"]
    assert body["total"] == 6


async def test_the_best_of_every_class_follows_the_other_filters(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed(session)

    in_guild = await ranking(client, best_per_class=True, guild="Fortress")
    tanks = await ranking(client, best_per_class=True, role="tank")

    assert names(in_guild) == ["Aaa", "Hybrid", "Bbb", "Low"]
    assert names(tanks) == ["Ccc"]


async def test_the_ranking_of_one_realm(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)
    for name, realm in (("Aaa", "tarren-mill"), ("Ddd", "quelthalas")):
        await session.execute(
            update(Character).where(Character.name == name).values(realm_slug=realm)
        )
    await session.commit()

    assert names(await ranking(client, realm="Tarren Mill")) == ["Aaa"]
    both = await ranking(client, realm=["tarren-mill", "Quel'Thalas"])
    assert names(both) == ["Aaa", "Ddd"]
    assert both["total"] == 2
    assert names(await ranking(client, realm="tarren-mill", class_name="Warrior")) == []
    assert names(await ranking(client, realm="quelthalas", best_per_class=True)) == ["Ddd"]
    # A similar name is looked for on the asked realm only: "Aab" is not "Aaa" of another one.
    assert names(await ranking(client, realm="quelthalas", name="Dddd")) == ["Ddd"]
    assert names(await ranking(client, realm="nowhere")) == []
