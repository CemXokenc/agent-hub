"""The TTL cache of the website: it keeps good answers for a short time and stays small."""

from typing import Any

import httpx
import pytest

from app.clients.api import ApiClient, ApiError
from app.web.cache import CachedApi

PROGRESS = {
    "raid": {"slug": "raid", "name": "The Raid", "is_current": True},
    "total": 0,
    "updated_at": None,
    "entries": [],
}
RANKING: dict[str, Any] = {"season": None, "total": 0, "entries": []}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def cached(body: Any, *, max_entries: int = 8) -> tuple[CachedApi, Clock, list[str]]:
    """A cache over a faked API that always answers `body`; `calls` lists what reached the API."""
    clock = Clock()
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=body)

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="http://api")
    api = CachedApi(ApiClient(http), ttl_seconds=30, max_entries=max_entries, clock=clock)
    return api, clock, calls


async def test_an_answer_is_kept_until_the_ttl_is_over() -> None:
    api, clock, calls = cached([])

    await api.raids()
    clock.now += 29
    await api.raids()
    assert len(calls) == 1

    clock.now += 2
    await api.raids()
    assert len(calls) == 2


async def test_different_parameters_are_different_answers() -> None:
    api, _, calls = cached(RANKING)

    async def ask(limit: int) -> object:
        return await api.ranking(
            guilds=["A"], guildless=False, class_name=None, spec=None, role="all",
            min_score=0, limit=limit,
        )  # fmt: skip

    first = await ask(5)

    assert await ask(5) is first
    assert await ask(6) is not first
    assert len(calls) == 2


async def test_the_cache_forgets_the_least_recently_used_answer() -> None:
    api, _, calls = cached(PROGRESS, max_entries=2)

    await api.raid_progress(raid="a", limit=1)
    await api.raid_progress(raid="b", limit=1)
    await api.raid_progress(raid="a", limit=1)  # a is used again: b is now the oldest
    await api.raid_progress(raid="c", limit=1)  # b is forgotten
    reached = len(calls)
    await api.raid_progress(raid="a", limit=1)
    await api.raid_progress(raid="b", limit=1)

    assert len(calls) == reached + 1  # only b went to the API again


async def test_an_error_is_not_kept() -> None:
    answers = iter([httpx.Response(500), httpx.Response(200, json=[])])
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: next(answers)), base_url="http://api"
    )
    api = CachedApi(ApiClient(http), ttl_seconds=30, max_entries=8)

    with pytest.raises(ApiError):
        await api.raids()
    assert await api.raids() == []
