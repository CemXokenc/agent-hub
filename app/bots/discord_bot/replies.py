"""What the bot answers: data from the API turned into pages of text.

Nothing here talks to Discord, so it can be tested without a token or a connection.
Guild and boss names are user-provided data and are always escaped before being shown.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

from discord.utils import escape_markdown

from app.bots.discord_bot.api import ApiClient
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.schemas import UwfKillRead

# Discord allows 4096 characters in an embed description.
MAX_DESCRIPTION = 4096
MAX_LINES = 20

ABOUT_US_URL = "https://youtu.be/xvpVTd1gt5Q"
RULES_URL = (
    "https://cdn.discordapp.com/attachments/786720808788688918/1202356554523742289/image.png"
    "?ex=65e8d84d&is=65d6634d&hm=dee787e24cb77005a58568556547af37a24fe98bfcb11c1f6ecabc1bf72842ff&"
)
SOURCE_URL = "https://github.com/CemXokenc/uawowguilds"

HELP_TEXT = f"""**/guilds** - Guilds we track.

**/uwf** - Ukrainian World First: raid ranking history of Ukrainian guilds.
- `view`: `results` (default), `champions` (guilds that finished 1st at least once) \
or `stats` (every guild that appeared in the rankings)
- `expansion`: only one expansion, e.g. Midnight
- `season`: only one season number

**/about_us** - Learn more about us.

**/rules** - Rules.

**/help** - Information about the available commands.

Source code: {SOURCE_URL}"""

UwfView = Literal["results", "champions", "stats"]


@dataclass(frozen=True)
class Reply:
    title: str
    pages: tuple[str, ...]
    summary: str | None = None  # shown in the footer of every page


def paginate(lines: Sequence[str], *, header: str = "") -> list[str]:
    """Join lines into pages within both limits; the header is repeated on every page."""
    prefix = f"{header}\n" if header else ""
    limit = MAX_DESCRIPTION - len(prefix)
    pages: list[list[str]] = []
    size = 0
    for line in lines:
        line = line[:limit]
        # +1 is the newline that joins this line to the page.
        if not pages or len(pages[-1]) >= MAX_LINES or size + 1 + len(line) > limit:
            pages.append([line])
            size = len(line)
        else:
            pages[-1].append(line)
            size += 1 + len(line)
    return [prefix + "\n".join(page) for page in pages]


async def guilds_reply(api: ApiClient) -> Reply:
    title = "Tracked guilds"
    guilds = sorted(await api.tracked_guilds(), key=lambda g: (g.name.casefold(), g.id))
    if not guilds:
        return Reply(title, ("No guilds are tracked yet.",))
    lines = []
    for number, guild in enumerate(guilds, start=1):
        realm = escape_markdown(_realm_name(guild.realm_slug))
        line = f"{number}. **{escape_markdown(guild.name)}**, {realm} ({guild.region.upper()})"
        if guild.game_version != DEFAULT_VERSION.value:
            line += f" [{guild.game_version}]"
        lines.append(line)
    return Reply(title, tuple(paginate(lines)), f"Total: {len(guilds)}")


async def uwf_reply(
    api: ApiClient,
    *,
    view: UwfView = "results",
    expansion: str | None = None,
    season: int | None = None,
) -> Reply:
    title = "Ukrainian World First"
    kills = await api.uwf_kills(game_version=DEFAULT_VERSION.value)
    if expansion is not None:
        wanted = expansion.strip().casefold()
        kills = [k for k in kills if k.expansion.casefold() == wanted]
    if season is not None:
        kills = [k for k in kills if k.season == season]
    if not kills:
        return Reply(title, ("Nothing found.",))

    # The API returns seasons in chronological order, the best world rank first in each.
    seasons = [list(rows) for _, rows in groupby(kills, key=lambda k: (k.expansion, k.season))]
    if view == "results":
        pages = [page for rows in reversed(seasons) for page in _season_pages(rows)]
        return Reply(title, tuple(pages), "Newest season first")

    placements = _placements(seasons)
    if view == "champions":
        champions = sorted(
            (places for places in placements if 1 in places[1]),
            key=lambda p: (-p[1].count(1), sum(p[1]) / len(p[1]), p[0].casefold()),
        )
        lines = [
            f"{number}. **{escape_markdown(name)}** - wins: {places.count(1)}"
            for number, (name, places) in enumerate(champions, start=1)
        ]
        return Reply(f"{title} · Champions", tuple(paginate(lines)))

    ranking = sorted(placements, key=lambda p: (-len(p[1]), min(p[1]), p[0].casefold()))
    lines = [
        f"{number}. **{escape_markdown(name)}** - entries: {len(places)}, best place: {min(places)}"
        for number, (name, places) in enumerate(ranking, start=1)
    ]
    return Reply(f"{title} · Guild statistics", tuple(paginate(lines)))


def _realm_name(slug: str) -> str:
    return slug.replace("-", " ").title()


def _season_pages(rows: Sequence[UwfKillRead]) -> list[str]:
    first = rows[0]
    header = (
        f"**{escape_markdown(first.expansion)} · Season {first.season}** - "
        f"{escape_markdown(first.boss)}"
    )
    lines = []
    for place, kill in enumerate(rows, start=1):
        parts = [
            f"{place}. **{escape_markdown(kill.guild_name)}**",
            escape_markdown(_realm_name(kill.realm_slug)),
        ]
        if kill.progress:
            parts.append(escape_markdown(kill.progress))
        parts.append(f"{kill.world_rank} rank")
        if kill.pulls:
            parts.append(f"{kill.pulls} pulls")
        line = ", ".join(parts)
        if kill.renamed_to_name:
            line += f" → {escape_markdown(kill.renamed_to_name)}"
            if kill.renamed_to_realm_slug:
                line += f", {escape_markdown(_realm_name(kill.renamed_to_realm_slug))}"
        lines.append(line)
    return paginate(lines, header=header)


def _placements(seasons: Sequence[Sequence[UwfKillRead]]) -> list[tuple[str, list[int]]]:
    """For every guild: its latest spelling and its place in each season it appeared in."""
    names: dict[str, str] = {}
    places: dict[str, list[int]] = {}
    for rows in seasons:
        for place, kill in enumerate(rows, start=1):
            key = kill.guild_name.casefold()
            names[key] = kill.guild_name
            places.setdefault(key, []).append(place)
    return [(names[key], places[key]) for key in names]
