"""Rate limiter and retry transport, tested with a fake clock: no real waiting."""

from collections.abc import Callable, Iterator

import httpx
import pytest

from app.integrations.resilience import RateLimiter, ResilientTransport


class FakeTime:
    """A clock that only moves when somebody 'sleeps', and remembers every sleep."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


# ---------------------------------------------------------------- RateLimiter


async def test_limiter_allows_calls_within_budget() -> None:
    fake = FakeTime()
    limiter = RateLimiter(3, 10, clock=fake.clock, sleep=fake.sleep)

    for _ in range(3):
        await limiter.acquire()

    assert fake.sleeps == []  # three calls fit into a window of three


async def test_limiter_waits_when_window_is_full() -> None:
    fake = FakeTime()
    limiter = RateLimiter(2, 10, clock=fake.clock, sleep=fake.sleep)

    for _ in range(3):
        await limiter.acquire()

    assert fake.sleeps == [10.0]  # the third call waits until the first one leaves the window


async def test_limiter_does_not_wait_after_a_quiet_period() -> None:
    fake = FakeTime()
    limiter = RateLimiter(1, 10, clock=fake.clock, sleep=fake.sleep)
    await limiter.acquire()

    fake.now += 11  # time passes on its own
    await limiter.acquire()

    assert fake.sleeps == []  # unlike the old "sleep after every N requests" approach


@pytest.mark.parametrize(("max_calls", "period"), [(0, 10), (1, 0), (-1, 5)])
def test_limiter_rejects_invalid_settings(max_calls: int, period: float) -> None:
    with pytest.raises(ValueError, match="max_calls"):
        RateLimiter(max_calls, period)


# ----------------------------------------------------------- ResilientTransport


class Script:
    """Replays a list of outcomes (a status code, or an exception to raise) and counts calls."""

    def __init__(self, *outcomes: int | Exception, headers: dict[str, str] | None = None) -> None:
        self._outcomes: Iterator[int | Exception] = iter(outcomes)
        self._headers = headers or {}
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        outcome = next(self._outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, headers=self._headers)


def make_client(
    script: Callable[[httpx.Request], httpx.Response], fake: FakeTime
) -> httpx.AsyncClient:
    transport = ResilientTransport(
        httpx.MockTransport(script),
        limiter=RateLimiter(1000, 1, clock=fake.clock, sleep=fake.sleep),
        retry_delays=(5, 20, 60),
        sleep=fake.sleep,
    )
    return httpx.AsyncClient(base_url="https://example.test", transport=transport)


async def test_retries_server_errors_until_success() -> None:
    fake, script = FakeTime(), Script(503, 503, 200)

    async with make_client(script, fake) as client:
        response = await client.get("/x")

    assert response.status_code == 200
    assert script.calls == 3
    assert fake.sleeps == [5.0, 20.0]  # the schedule of the old bot: 5, 20, 60


async def test_gives_up_and_returns_the_last_response() -> None:
    fake, script = FakeTime(), Script(503, 503, 503, 503)

    async with make_client(script, fake) as client:
        response = await client.get("/x")

    assert response.status_code == 503  # the caller decides what to do with it
    assert script.calls == 4
    assert fake.sleeps == [5.0, 20.0, 60.0]


async def test_respects_retry_after_header() -> None:
    fake, script = FakeTime(), Script(429, 200, headers={"Retry-After": "7"})

    async with make_client(script, fake) as client:
        response = await client.get("/x")

    assert response.status_code == 200
    assert fake.sleeps == [7.0]


async def test_ignores_retry_after_http_date() -> None:
    fake = FakeTime()
    script = Script(429, 200, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})

    async with make_client(script, fake) as client:
        await client.get("/x")

    assert fake.sleeps == [5.0]  # falls back to our own schedule


async def test_does_not_retry_client_errors() -> None:
    fake, script = FakeTime(), Script(404)

    async with make_client(script, fake) as client:
        response = await client.get("/x")

    assert response.status_code == 404
    assert script.calls == 1
    assert fake.sleeps == []


async def test_retries_network_errors() -> None:
    fake = FakeTime()
    script = Script(httpx.ConnectError("boom"), httpx.ReadTimeout("slow"), 200)

    async with make_client(script, fake) as client:
        response = await client.get("/x")

    assert response.status_code == 200
    assert script.calls == 3


async def test_raises_when_network_keeps_failing() -> None:
    fake = FakeTime()
    script = Script(*(httpx.ConnectError("boom") for _ in range(4)))

    async with make_client(script, fake) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get("/x")

    assert script.calls == 4


async def test_every_attempt_counts_against_the_rate_limit() -> None:
    fake, script = FakeTime(), Script(503, 200)
    transport = ResilientTransport(
        httpx.MockTransport(script),
        limiter=RateLimiter(1, 100, clock=fake.clock, sleep=fake.sleep),
        retry_delays=(0,),
        sleep=fake.sleep,
    )

    async with httpx.AsyncClient(base_url="https://example.test", transport=transport) as client:
        await client.get("/x")

    # the retry is a second request, so the limiter (1 per 100 s) made it wait
    assert 100.0 in fake.sleeps


async def test_logs_every_retry_without_the_query(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeTime()
    script = Script(429, httpx.ConnectError("boom"), 200)

    async with make_client(script, fake) as client:
        await client.get("/characters/profile?name=Someone")

    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 2
    assert "/characters/profile after status 429 (attempt 1 of 4)" in messages[0]
    assert "after ConnectError (attempt 2 of 4)" in messages[1]
    assert not any("Someone" in message for message in messages)
