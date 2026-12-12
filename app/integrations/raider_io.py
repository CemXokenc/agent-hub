"""Client for the external raider.io API.

This package is the only place that knows about raider.io. The rest of the application
works with our own schemas, so when raider.io changes its format only this file needs fixing.
"""

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

BASE_URL = "https://raider.io/api/v1"


class RaiderIoError(Exception):
    """Any failure while talking to raider.io."""


class GuildNotFoundError(RaiderIoError):
    """raider.io does not know this guild (HTTP 404)."""


class RaiderIoGuild(BaseModel):
    """Only the response fields we need. Pydantic ignores the rest."""

    model_config = ConfigDict(extra="ignore")

    name: str


def make_client() -> httpx.AsyncClient:
    """Create an HTTP client. Reusing one client for many requests is faster (connection reuse).

    TODO: rate limiting (raider.io limits) goes here once we sync many guilds.
    """
    return httpx.AsyncClient(base_url=BASE_URL, timeout=30)


async def fetch_guild(
    client: httpx.AsyncClient, *, region: str, realm: str, name: str
) -> RaiderIoGuild:
    # The client is passed in (not created here) so tests can inject a fake one
    # and never touch the real network.
    try:
        response = await client.get(
            "/guilds/profile", params={"region": region, "realm": realm, "name": name}
        )
    except httpx.HTTPError as error:
        raise RaiderIoError(f"Network error: {error}") from error

    if response.status_code == 404:
        raise GuildNotFoundError(f"Guild {name!r} ({region}/{realm}) not found")
    try:
        response.raise_for_status()
        return RaiderIoGuild.model_validate(response.json())
    except httpx.HTTPStatusError as error:
        raise RaiderIoError(f"raider.io returned {response.status_code}") from error
    except (ValueError, ValidationError) as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
