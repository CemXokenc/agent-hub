"""Rules for requests that reach the API from the internet: read-only, no diagnostics and a
rate limit per address.

The counters live in the memory of the process: enough for ONE API process, lost on restart.
"""

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import ceil

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse

from app.core.constants import (
    PRIVATE_PATH_PREFIXES,
    PROXY_CLIENT_HEADER,
    PUBLIC_API_PREFIX,
    PUBLIC_METHODS,
    PUBLIC_RATE_LIMIT,
    PUBLIC_RATE_MAX_CLIENTS,
    PUBLIC_RATE_WINDOW_SECONDS,
)


@dataclass
class _Window:
    started: float
    count: int = 0


class RateLimiter:
    """Fixed window per client. Bounded, so made-up addresses cannot fill the memory."""

    def __init__(
        self,
        *,
        limit: int = PUBLIC_RATE_LIMIT,
        window_seconds: float = PUBLIC_RATE_WINDOW_SECONDS,
        max_clients: int = PUBLIC_RATE_MAX_CLIENTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window_seconds = window_seconds
        self._max_clients = max_clients
        self._clock = clock
        self._windows: OrderedDict[str, _Window] = OrderedDict()

    def retry_after(self, client: str) -> int | None:
        """Count one request. None if it is allowed, else the seconds left to wait."""
        now = self._clock()
        window = self._windows.get(client)
        if window is None or now - window.started >= self._window_seconds:
            window = self._windows[client] = _Window(started=now)
        self._windows.move_to_end(client)
        if len(self._windows) > self._max_clients:
            self._windows.popitem(last=False)
        if window.count >= self._limit:
            return ceil(window.started + self._window_seconds - now)
        window.count += 1
        return None


def _refusal(code: int, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=code, headers=headers)


def add_public_access_rules(app: FastAPI, limiter: RateLimiter) -> None:
    @app.middleware("http")
    async def public_access(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        forwarded = request.headers.get(PROXY_CLIENT_HEADER)
        if forwarded is None:
            return await call_next(request)

        # The last address is the one our proxy saw; earlier ones can be made up by the client.
        client = forwarded.rsplit(",", 1)[-1].strip()
        retry_after = limiter.retry_after(client)
        if retry_after is not None:
            return _refusal(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many requests. Try again later.",
                {"Retry-After": str(retry_after)},
            )
        if request.url.path.startswith(PRIVATE_PATH_PREFIXES):
            return _refusal(status.HTTP_404_NOT_FOUND, "Not Found")
        if request.method not in PUBLIC_METHODS:
            return _refusal(
                status.HTTP_405_METHOD_NOT_ALLOWED,
                "The public API is read-only.",
                {"Allow": ", ".join(sorted(PUBLIC_METHODS))},
            )
        # Lets /docs and openapi.json point to the public address, without a setting.
        request.scope["root_path"] = PUBLIC_API_PREFIX
        return await call_next(request)
