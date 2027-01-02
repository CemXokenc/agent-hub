"""Which request of the REST API every tool ends in (the API is faked)."""

from typing import Any

import httpx
import pytest

from app.bots.common import constants as bots
from app.clients.api import ApiClient, ApiError
from app.orchestrator.constants import TOURNAMENT_GUILD
from app.orchestrator.modules import wow_data
from app.orchestrator.modules.wow import (
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
)


@pytest.mark.parametrize(
    ("request_", "path", "params"),
    [
        (GuildsRequest(raid="nerubar-palace"), "/raids/progress", {"raid": "nerubar-palace"}),
        (RankRequest(class_names=("Mage",)), "/characters/ranking", {"class_name": "Mage"}),
        (TournamentRequest("four_roles"), "/tournament", {"format": "four_roles"}),
        (UwfRequest(view="stats", season=2), "/uwf", {"game_version": "retail"}),
    ],
)
async def test_each_request_calls_its_endpoint(
    request_: WowRequest, path: str, params: dict[str, Any]
) -> None:
    seen: list[httpx.Request] = []

    def handler(sent: httpx.Request) -> httpx.Response:
        seen.append(sent)
        return httpx.Response(500)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://api"
    ) as client:
        with pytest.raises(ApiError):
            await wow_data.fetch(ApiClient(client), request_)

    assert seen[0].url.path == path
    assert params.items() <= dict(seen[0].url.params).items()


def test_every_tool_has_a_name() -> None:
    assert sorted(wow_data.TOOL_NAMES.values()) == [
        "wow_cutoffs",
        "wow_guilds",
        "wow_rank",
        "wow_tournament",
        "wow_uwf",
    ]


def test_the_tournament_guild_is_the_one_of_the_bots() -> None:
    ours, theirs = TOURNAMENT_GUILD, bots.TOURNAMENT_GUILD

    assert (ours.region, ours.realm, ours.name) == (theirs.region, theirs.realm, theirs.name)


@pytest.mark.parametrize(("asked", "sent"), [(None, "20"), (10, "10"), (500, "50")])
async def test_the_rank_limit_is_capped_and_names_are_sent(asked: int | None, sent: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://api"
    ) as client:
        with pytest.raises(ApiError):
            await wow_data.fetch(
                ApiClient(client), RankRequest(character_names=("A", "B"), limit=asked)
            )

    assert seen[0].url.params["limit"] == sent
    assert seen[0].url.params.get_list("name") == ["A", "B"]


async def test_the_realms_of_the_ranking_are_sent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(500)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://api"
    ) as client:
        with pytest.raises(ApiError):
            await wow_data.fetch(ApiClient(client), RankRequest(realms=("tarren-mill",)))

    assert seen[0].url.params.get_list("realm") == ["tarren-mill"]
