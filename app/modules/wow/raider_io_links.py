"""Links to the pages of guilds and characters on raider.io. Pure functions, no network."""

from urllib.parse import quote

from app.modules.wow.constants import FOREVER_RAIDER_IO_SITE_URL, RAIDER_IO_SITE_URL


def character_url(region: str, realm_slug: str, name: str) -> str:
    return _page_url(RAIDER_IO_SITE_URL, "characters", region, realm_slug, name)


def guild_url(region: str, realm_slug: str, name: str) -> str:
    return _page_url(RAIDER_IO_SITE_URL, "guilds", region, realm_slug, name)


def forever_guild_url(region: str, ruleset: str, name: str) -> str:
    return _page_url(FOREVER_RAIDER_IO_SITE_URL, "guilds", region, ruleset, name)


def _page_url(site: str, kind: str, *parts: str) -> str:
    # Everything is encoded: a space or a bracket would end a Markdown link too early.
    return "/".join([site, kind, *(quote(part, safe="") for part in parts)])
