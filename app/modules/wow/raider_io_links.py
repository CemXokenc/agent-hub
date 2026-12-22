"""Links to the pages of guilds and characters on raider.io. Pure functions, no network."""

from urllib.parse import quote

from app.modules.wow.constants import RAIDER_IO_SITE_URL


def character_url(region: str, realm_slug: str, name: str) -> str:
    return _page_url("characters", region, realm_slug, name)


def guild_url(region: str, realm_slug: str, name: str) -> str:
    return _page_url("guilds", region, realm_slug, name)


def _page_url(kind: str, *parts: str) -> str:
    # Everything is encoded: a space or a bracket would end a Markdown link too early.
    return "/".join([RAIDER_IO_SITE_URL, kind, *(quote(part, safe="") for part in parts)])
