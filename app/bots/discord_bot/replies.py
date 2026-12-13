"""What the bot answers: data from the API turned into text.

Nothing here talks to Discord, so it can be tested without a token or a connection.
Guild and boss names are user-provided data and are always escaped before being shown.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from discord.utils import escape_markdown

from app.bots.discord_bot.api import ApiClient
from app.modules.wow.game_versions import DEFAULT_VERSION

# Discord allows 4096 characters in an embed description.
MAX_DESCRIPTION = 4096
MAX_LINES = 20

HELP_TEXT = (
    "**/guilds** `[page]` - гільдії, які ми відстежуємо\n"
    "**/uwf** `[season]` `[expansion]` `[page]` - Ukrainian World First "
    "(без параметрів: останній сезон)\n"
    "**/help** - ця довідка"
)


@dataclass(frozen=True)
class Reply:
    title: str
    description: str
    footer: str | None = None


def paginate(lines: Sequence[str]) -> list[str]:
    """Join lines into pages that respect both the line and the character limit."""
    pages: list[list[str]] = []
    size = 0
    for line in lines:
        line = line[:MAX_DESCRIPTION]
        # +1 is the newline that joins this line to the page.
        if not pages or len(pages[-1]) >= MAX_LINES or size + 1 + len(line) > MAX_DESCRIPTION:
            pages.append([line])
            size = len(line)
        else:
            pages[-1].append(line)
            size += 1 + len(line)
    return ["\n".join(page) for page in pages]


def _page_reply(title: str, lines: Sequence[str], page: int, total: str) -> Reply:
    pages = paginate(lines)
    number = min(max(page, 1), len(pages))  # a page out of range shows the nearest one
    return Reply(title, pages[number - 1], f"Сторінка {number}/{len(pages)} · {total}")


async def guilds_reply(api: ApiClient, *, page: int = 1) -> Reply:
    title = "Гільдії"
    guilds = sorted(await api.tracked_guilds(), key=lambda g: (g.name.casefold(), g.id))
    if not guilds:
        return Reply(title, "Поки що жодної гільдії не відстежується.")
    lines = []
    for guild in guilds:
        realm = escape_markdown(guild.realm_slug)
        line = f"**{escape_markdown(guild.name)}** - {realm} ({guild.region.upper()})"
        if guild.game_version != DEFAULT_VERSION.value:
            line += f" [{guild.game_version}]"
        lines.append(line)
    return _page_reply(title, lines, page, f"усього: {len(guilds)}")


async def uwf_reply(
    api: ApiClient, *, season: int | None = None, expansion: str | None = None, page: int = 1
) -> Reply:
    """One season of the history: the latest one that matches the filters."""
    kills = await api.uwf_kills(game_version=DEFAULT_VERSION.value)
    if expansion is not None:
        wanted = expansion.strip().casefold()
        kills = [k for k in kills if k.expansion.casefold() == wanted]
    if season is not None:
        kills = [k for k in kills if k.season == season]
    if not kills:
        return Reply("Ukrainian World First", "Нічого не знайдено.")

    # The API returns seasons in chronological order, so the last row belongs to the latest one.
    latest = kills[-1]
    chosen = [k for k in kills if (k.expansion, k.season) == (latest.expansion, latest.season)]
    lines = []
    for place, kill in enumerate(chosen, start=1):
        line = (
            f"{place}. **{escape_markdown(kill.guild_name)}** "
            f"({escape_markdown(kill.realm_slug)}) - WR {kill.world_rank}"
        )
        if kill.progress:
            line += f", {escape_markdown(kill.progress)}"
        if kill.pulls:
            line += f", пули: {kill.pulls}"
        lines.append(line)
    # Embed titles have their own, smaller limit of 256 characters.
    title = f"UWF · {latest.expansion}, сезон {latest.season}: {latest.boss}"[:256]
    return _page_reply(title, lines, page, f"результатів: {len(chosen)}")
