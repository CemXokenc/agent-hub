"""Client-side resilience for outgoing HTTP calls: rate limiting and retries.

Both are implemented as an httpx *transport* wrapper. That keeps the rest of the code
(`fetch_guild`, tests, ...) unaware of them: it just uses a normal `httpx.AsyncClient`.

Ideas carried over from the old bot: retry on 429/5xx with growing pauses (5, 20, 60 s),
and a hard cap on requests per time window so raider.io does not ban us.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence

import httpx

from app.integrations.constants import (
    MAX_RETRY_AFTER_SECONDS,
    RETRY_DELAYS_SECONDS,
    RETRY_STATUSES,
)

logger = logging.getLogger(__name__)

# Clock and sleep are injectable so tests can run instantly with a fake clock.
Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


class RateLimiter:
    """Sliding-window limiter: at most `max_calls` calls in any `period` seconds.

    Better than the old "sleep 120 s after every 190th request": that wasted time after a
    quiet period and still allowed a burst at the start of each block.
    """

    def __init__(
        self,
        max_calls: int,
        period: float,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if max_calls < 1 or period <= 0:
            raise ValueError("max_calls must be >= 1 and period must be > 0")
        self._max_calls = max_calls
        self._period = period
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()  # timestamps of recent calls, oldest first
        self._lock = asyncio.Lock()  # waiters queue up here in FIFO order

    async def acquire(self) -> None:
        """Wait until one more call is allowed, then register it."""
        async with self._lock:
            while True:
                now = self._clock()
                # Forget calls that already left the window.
                while self._calls and now - self._calls[0] >= self._period:
                    self._calls.popleft()
                if len(self._calls) < self._max_calls:
                    self._calls.append(now)
                    return
                # The window is full: sleep until the oldest call expires, then re-check.
                await self._sleep(self._period - (now - self._calls[0]))


class ResilientTransport(httpx.AsyncBaseTransport):
    """Wraps another transport: every attempt passes the rate limiter, failures are retried."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        *,
        limiter: RateLimiter,
        retry_delays: Sequence[float] = RETRY_DELAYS_SECONDS,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._inner = inner
        self._limiter = limiter
        self._retry_delays = retry_delays
        self._sleep = sleep
        self._max_attempts = len(retry_delays) + 1

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        for attempt in range(1, self._max_attempts + 1):
            is_last = attempt == self._max_attempts
            await self._limiter.acquire()  # every attempt counts against the limit
            try:
                response = await self._inner.handle_async_request(request)
            except httpx.TransportError as error:  # network error, timeout, ...
                if is_last:
                    raise
                delay = self._delay(attempt, None)
                self._log_retry(request, type(error).__name__, attempt, delay)
                await self._sleep(delay)
                continue

            if is_last or response.status_code not in RETRY_STATUSES:
                return response  # success, or a failure we should not retry (e.g. 404)
            delay = self._delay(attempt, response)
            self._log_retry(request, f"status {response.status_code}", attempt, delay)
            await response.aclose()  # release the connection of the discarded response
            await self._sleep(delay)
        raise AssertionError("unreachable")  # the loop always returns or raises

    def _log_retry(self, request: httpx.Request, reason: str, attempt: int, delay: float) -> None:
        """Without this a retry that succeeds leaves no trace, so throttling stays invisible."""
        # The path only: the query string adds nothing needed to spot throttling.
        logger.warning(
            "Retrying %s after %s (attempt %d of %d), waiting %.0f s",
            request.url.path,
            reason,
            attempt,
            self._max_attempts,
            delay,
        )

    def _delay(self, attempt: int, response: httpx.Response | None) -> float:
        """Pause before the next attempt: the server's Retry-After if given, else our schedule."""
        if response is not None:
            header = response.headers.get("Retry-After")
            if header is not None:
                try:
                    return min(max(float(header), 0.0), MAX_RETRY_AFTER_SECONDS)
                except ValueError:
                    pass  # Retry-After can also be an HTTP date; fall back to our schedule
        return float(self._retry_delays[attempt - 1])

    async def aclose(self) -> None:
        await self._inner.aclose()
