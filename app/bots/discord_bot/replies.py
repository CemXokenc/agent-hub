"""What the bot answers: data from the API turned into pages of text.

Nothing here talks to Discord, so it can be tested without a token or a connection.
Guild and boss names are user-provided data and are always escaped before being shown.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from itertools import groupby
from typing import Literal

from discord.utils import escape_markdown

from app.bots.common.constants import (
    ALL_GUILDS_WORD,
    FOREVER_GUILDS_TITLE,
    FOREVER_INCOMPLETE_PULLS_NOTE,
    FOREVER_NO_GUILDS,
    FOREVER_NO_RAID_OPTION,
    FOREVER_ONLY_TIER_OPTION,
    POWERED_BY,
    SILVER_MARKER,
    TOP_MARKER,
    TOURNAMENT_GUILD,
)
from app.bots.common.helpers import (
    age_text,
    check_class_and_spec,
    cutoff_marker,
    cutoff_summary,
    forever_details,
    medals_text,
    page_count,
    parse_guilds,
    project_links,
    weekly_gain_suffix,
)
from app.bots.discord_bot.constants import (
    EMBED_TOTAL_LIMIT,
    MAX_DESCRIPTION,
    MAX_EMBEDS,
    MAX_LINES,
    MORE_NOTE_RESERVE,
    UWF_PAD_WIDTH,
)
from app.clients.api import ApiClient, ApiError
from app.modules.wow.constants import RANKING_DEFAULT_LIMIT, TOURNAMENT_MIN_SCORE
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.raider_io_links import character_url, forever_guild_url, guild_url
from app.modules.wow.raids import LETTER_OF_DIFFICULTY, RaidDifficulty
from app.modules.wow.schemas import (
    ForeverProgressEntryRead,
    ForeverRaidRead,
    RaidProgressEntryRead,
    RankedCharacterRead,
    RankingRead,
    TournamentCategoryRead,
    UwfKillRead,
)
from app.modules.wow.uwf_views import MedalRow, StatsRow, kill_url, medal_table, statistics

_LINKS = "\n".join(f"{label}: {url}" for label, url in project_links())

HELP_TEXT = f"""**/guilds** - Raid progress ranking of our guilds: bosses, world rank, pulls, \
best %. Refreshed every 20 minutes in the evening (20:00-03:00), the rest of the day you see \
the last result.
- `version`: `retail` (default) or `forever` (WoW Forever: one table per tier)
- `tier`: WoW Forever only (default: the newest one somebody has a kill in)
- `raid`: which raid, retail only (default: the current one)
- {TOP_MARKER} marks the guilds that cleared the whole raid on mythic (Forever: every boss of
  the tier)

**/uwf** - Ukrainian World First: raid ranking history of Ukrainian guilds.
- `view`: `results` (default), `champions` (a medal table: how many times a guild finished 1st, \
2nd and 3rd) or `stats` (every guild that appeared in the rankings, the best place first)
- `expansion`: only one expansion, e.g. Midnight (all its seasons are shown at once, season 1 \
on top)
- `season`: only one season number

**/rank** - Mythic+ ranking of the characters we track.
- `guilds`: `all`, or names separated by commas (`none` adds characters without a guild)
- Several guilds: pick a suggestion, click the `guilds` field again, type `,` and the next name
- `class`, `spec`: only this class / specialization (the spec needs the class)
- `role`: sort by the overall, DPS, healer or tank rating
- {TOP_MARKER} marks the players whose overall rating is in the top 0.1% of their region
- {SILVER_MARKER} marks those in the top 1% (but not in the top 0.1%)

**/tournament** - The best players of {TOURNAMENT_GUILD.name} per role.
- `format`: group the players as Tank / Healer / DPS, or split DPS into melee and ranged

**/help** - Information about the available commands.

Powered by {POWERED_BY}

{_LINKS}"""

ASSISTANT_NOTICE = (
    "*Your messages to the assistant are processed by cloud AI models and are stored.*"
)
# Added to /help when free text is on.
ASSISTANT_HELP = f"""**Free text** - ask in your own words, in Ukrainian too, without commands.
- In a direct message to me: just write.
- On a server: mention me (@) in the message. Only members with certain roles can do that.
You can ask about:
- Mythic+ ranking by class, spec, role, guild or character name: `топ 10 анхолі дк`
- The score needed for the top 0.1% and 1%: `який катоф на 0.1?`
- Raid progress of guilds, Cutting Edge, world rank: `гільдії з кромкою`
- The tournament of our guild: `топ 3 кожної ролі в турнірі`
- Ukrainian World First history: `хто найчастіше вигравав UWF?`
Current season only, no filter by realm or region.
{ASSISTANT_NOTICE}"""

UwfView = Literal["results", "champions", "stats"]


@dataclass(frozen=True)
class Reply:
    title: str
    pages: tuple[str, ...]
    summary: str | None = None  # shown in the footer of every page
    # True: every page is its own embed of ONE message and there are no buttons.
    all_at_once: bool = False
    # A list too long to fetch at once: `pages` holds only the first page and a click on a page
    # button loads another one.
    load_page: Callable[[int], Awaitable[str]] | None = None
    total_pages: int = 0  # set together with load_page

    @property
    def page_count(self) -> int:
        return self.total_pages or len(self.pages)


def link(text: str, url: str) -> str:
    return f"[{escape_markdown(text)}]({url})"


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


def forever_guild_line(entry: ForeverProgressEntryRead, raids: Sequence[ForeverRaidRead]) -> str:
    url = forever_guild_url(entry.region, entry.ruleset, entry.guild)
    marker = f"{TOP_MARKER} " if entry.cleared else ""
    parts = [f"{entry.place}. {marker}**{link(entry.guild, url)}**"]
    parts.extend(escape_markdown(part) for part in forever_details(entry, raids))
    return ", ".join(parts)


async def _forever_guilds_reply(
    api: ApiClient, *, tier: int | None, limit: int, now: datetime | None
) -> Reply:
    try:
        progress = await api.forever_progress(limit=limit, tier=tier)
    except ApiError as error:
        if error.status_code != HTTPStatus.NOT_FOUND or error.detail is None:
            raise
        return Reply(FOREVER_GUILDS_TITLE, (error.detail,))
    title = FOREVER_GUILDS_TITLE
    if progress.tier is not None:
        title = f"{title} · Tier {progress.tier}"
    if not progress.items:
        return Reply(title, (FOREVER_NO_GUILDS,))
    lines = [forever_guild_line(entry, progress.raids) for entry in progress.items]
    footer = [f"Showing {len(lines)} of {progress.total}"] if progress.total > len(lines) else []
    if progress.updated_at is not None:
        footer.append(f"Updated {age_text(progress.updated_at, now or datetime.now(UTC))}")
    if any(entry.pulls and entry.pulls_incomplete for entry in progress.items):
        footer.append(FOREVER_INCOMPLETE_PULLS_NOTE)
    summary = " · ".join(footer) or None
    return Reply(title, tuple(paginate(lines)), summary)


async def guilds_reply(
    api: ApiClient,
    *,
    version: str = DEFAULT_VERSION.value,
    raid: str | None = None,
    tier: int | None = None,
    limit: int,
    now: datetime | None = None,
) -> Reply:
    """The raid progress ranking of our guilds (the data is refreshed by the worker)."""
    if version == GameVersion.FOREVER.value:
        if raid is not None:
            return Reply(FOREVER_GUILDS_TITLE, (FOREVER_NO_RAID_OPTION,))
        return await _forever_guilds_reply(api, tier=tier, limit=limit, now=now)
    if tier is not None:
        return Reply("Guilds", (FOREVER_ONLY_TIER_OPTION,))
    result = await api.raid_progress(raid=raid, limit=limit)
    title = f"Guilds · {result.raid.name}"
    if not result.entries:
        return Reply(title, ("No guild has progress in this raid yet.",))
    lines = [guild_line(number, entry) for number, entry in enumerate(result.entries, start=1)]
    footer = [f"Showing {len(lines)} of {result.total}"] if result.total > len(lines) else []
    if result.updated_at is not None:
        footer.append(f"Updated {age_text(result.updated_at, now or datetime.now(UTC))}")
    return Reply(title, tuple(paginate(lines)), " · ".join(footer) or None)


def guild_line(number: int, entry: RaidProgressEntryRead) -> str:
    letter = LETTER_OF_DIFFICULTY[RaidDifficulty(entry.difficulty)]
    url = guild_url(entry.region, entry.realm_slug, entry.guild_name)
    cleared = (
        entry.difficulty == RaidDifficulty.MYTHIC and entry.bosses_killed == entry.bosses_total
    )
    # In front of the name: a mythic full clear of the raid is the guild's own achievement.
    marker = f"{TOP_MARKER} " if cleared else ""
    parts = [
        f"{number}. {marker}**{link(entry.guild_name, url)}**",
        escape_markdown(entry.realm_name),
        f"{entry.bosses_killed}/{entry.bosses_total} {letter}",
    ]
    if entry.world_rank:
        parts.append(f"{entry.world_rank} rank")
    if entry.pulls:
        parts.append(f"{entry.pulls} pulls")
    if entry.best_percent is not None:
        parts.append(f"{entry.best_percent:g}% best")
    return ", ".join(parts)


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
        return results_reply(title, seasons, one_expansion=expansion is not None)

    if view == "champions":
        lines = [champion_line(row) for row in medal_table(seasons)]
        return Reply(f"{title} · Champions", tuple(paginate(lines)))

    lines = [stats_line(row) for row in statistics(seasons)]
    return Reply(f"{title} · Guild statistics", tuple(paginate(lines)))


def results_reply(
    title: str, seasons: Sequence[Sequence[UwfKillRead]], *, one_expansion: bool
) -> Reply:
    if one_expansion and len(seasons) <= MAX_EMBEDS:
        return _expansion_reply(title, seasons)
    pages = [page for rows in reversed(seasons) for page in _season_pages(rows)]
    return Reply(title, tuple(pages), "Newest season first")


def champion_line(row: MedalRow) -> str:
    return (
        f"{row.number}. **{link(row.guild_name, row.url)}** - "
        f"{medals_text(row.gold, row.silver, row.bronze)}"
    )


def stats_line(row: StatsRow) -> str:
    return (
        f"{row.number}. **{link(row.guild_name, row.url)}** - "
        f"best place: {row.best_place}, cutting edges: {row.entries}"
    )


def _expansion_reply(title: str, seasons: Sequence[Sequence[UwfKillRead]]) -> Reply:
    """All seasons of one expansion in one message, the first season on top.

    The API orders seasons by when they were imported, so the order is made explicit here.
    """
    seasons = sorted(seasons, key=lambda rows: rows[0].season)
    summary = "Oldest season first"
    # The embeds of a message share one budget; the title and the footer take their part of it.
    budget = (EMBED_TOTAL_LIMIT - len(title) - len(summary)) // len(seasons)
    # Discord has no embed width setting: the widest line decides it. So every embed ends with an
    # invisible line of the same width. The zero-width space keeps it from being trimmed.
    padding = "\n" + "\u00a0" * UWF_PAD_WIDTH + "\u200b"
    limit = min(budget, MAX_DESCRIPTION) - len(padding)
    # The links are long. They never push a result out: if one season does not fit with them,
    # the whole message goes without links.
    links = all(len(_season_text(rows)) <= limit for rows in seasons)
    pages = tuple(
        fit_lines(_season_header(rows[0]), _season_lines(rows, links=links), limit) + padding
        for rows in seasons
    )
    return Reply(title, pages, summary, all_at_once=True)


def _season_header(first: UwfKillRead) -> str:
    return (
        f"**{escape_markdown(first.expansion)} · Season {first.season}** - "
        f"{escape_markdown(first.boss)}"
    )


def _season_pages(rows: Sequence[UwfKillRead]) -> list[str]:
    return paginate(_season_lines(rows), header=_season_header(rows[0]))


def _season_text(rows: Sequence[UwfKillRead]) -> str:
    return "\n".join([_season_header(rows[0]), *_season_lines(rows)])


def fit_lines(header: str, lines: Sequence[str], limit: int) -> str:
    """The header and the lines as ONE page of at most `limit` characters; the rest is cut."""
    text = header
    for index, line in enumerate(lines):
        # Only the last line may use the room kept for the note about the cut-off rest.
        room = limit if index == len(lines) - 1 else limit - MORE_NOTE_RESERVE
        if len(text) + 1 + len(line) > room:
            return f"{text}\n… and {len(lines) - index} more"
        text += f"\n{line}"
    return text


def _season_lines(rows: Sequence[UwfKillRead], *, links: bool = True) -> list[str]:
    lines = []
    for place, kill in enumerate(rows, start=1):
        # A renamed guild gets the link on the new name: the old page is gone.
        name = (
            link(kill.guild_name, kill_url(kill))
            if links and kill.renamed_to_name is None
            else escape_markdown(kill.guild_name)
        )
        parts = [
            f"{place}. **{name}**",
            escape_markdown(kill.realm_name),
        ]
        if kill.progress:
            parts.append(escape_markdown(kill.progress))
        parts.append(f"{kill.world_rank} rank")
        if kill.pulls:
            parts.append(f"{kill.pulls} pulls")
        line = ", ".join(parts)
        if kill.renamed_to_name:
            new_name = (
                link(kill.renamed_to_name, kill_url(kill))
                if links
                else escape_markdown(kill.renamed_to_name)
            )
            line += f" → {new_name}"
            if kill.renamed_to_realm_name:
                line += f", {escape_markdown(kill.renamed_to_realm_name)}"
        lines.append(line)
    return lines


RankRole = Literal["all", "dps", "healer", "tank"]


async def rank_reply(
    api: ApiClient,
    *,
    guilds: str = ALL_GUILDS_WORD,
    class_name: str | None = None,
    spec: str | None = None,
    role: RankRole = "all",
) -> Reply:
    title = "Mythic+ ranking"
    check = check_class_and_spec(class_name, spec)
    if check.error is not None:
        return Reply(title, (check.error,))
    canonical = check.class_name
    guild_filter = parse_guilds(guilds)
    shown_score = (spec or "").strip() or role
    header = escape_markdown(
        f"Class: {canonical or 'all'}"
        + (f" · Spec: {spec.strip()}" if spec else f" · Role: {role}")
        + f" · Guilds: {guilds.strip()}"
    )

    async def fetch(index: int) -> RankingRead:
        return await api.ranking(
            guilds=guild_filter.names,
            guildless=guild_filter.guildless,
            class_names=[canonical] if canonical else [],
            specs=[spec] if spec else [],
            roles=[role],
            limit=RANKING_DEFAULT_LIMIT,
            offset=index * RANKING_DEFAULT_LIMIT,
        )

    first = await fetch(0)
    if not first.entries:
        return Reply(title, ("Nothing found. Check the guild names and the filters.",))
    summary = cutoff_summary(first)

    def text_of(ranking: RankingRead, index: int) -> str:
        """One page of the API as one message: without the links when they do not fit."""
        start = index * RANKING_DEFAULT_LIMIT + 1
        for links in (True, False):
            lines = [
                ranked_line(number, entry, shown_score, links=links)
                for number, entry in enumerate(ranking.entries, start=start)
            ]
            pages = paginate(lines, header=header)
            if len(pages) == 1:
                return pages[0]
        return fit_lines(header, lines, MAX_DESCRIPTION)

    async def load_page(index: int) -> str:
        ranking = await fetch(index)
        if not ranking.entries:  # the data changed and the list got shorter
            return "This page is empty now. Run the command again."
        return text_of(ranking, index)

    pages = (text_of(first, 0),)
    total = page_count(first.total, RANKING_DEFAULT_LIMIT)
    if total == 1:
        return Reply(title, pages, summary)
    return Reply(title, pages, summary, load_page=load_page, total_pages=total)


def ranked_line(
    number: int, entry: RankedCharacterRead, shown_score: str, *, links: bool = True
) -> str:
    guild = escape_markdown(entry.guild_name) if entry.guild_name else "no guild"
    realm = escape_markdown(entry.realm_name)
    playing = " ".join(part for part in (entry.active_spec, entry.class_name) if part)
    url = character_url(entry.region, entry.realm_slug, entry.name)
    name = link(entry.name, url) if links else escape_markdown(entry.name)
    line = (
        f"{number}. **{name}** ({guild}, {realm}) - "
        f"{escape_markdown(playing)} - RIO {escape_markdown(shown_score)}: {entry.score:.1f}"
        f"{weekly_gain_suffix(entry)}"
    )
    # At the end of the line, so that the columns of the list stay in place.
    marker = cutoff_marker(entry)
    return f"{line} {marker}" if marker else line


TournamentFormatChoice = Literal["three_roles", "four_roles"]

_TOURNAMENT_LABELS = {
    "tank": "Tanks",
    "healer": "Healers",
    "dps": "DPS",
    "melee": "Melee DPS",
    "ranged": "Ranged DPS",
}


def tournament_page(category: TournamentCategoryRead) -> str:
    """One page per role: its header and its best players."""
    lines = [
        f"{number}. {escape_markdown(entry.name)} - "
        f"{escape_markdown(' '.join(p for p in (entry.active_spec, entry.class_name) if p))}"
        f" - {entry.score:.1f}"
        for number, entry in enumerate(category.entries, start=1)
    ]
    header = f"**{_TOURNAMENT_LABELS[category.key]}**"
    return "\n".join([header, *lines])


async def tournament_reply(api: ApiClient, *, tournament_format: TournamentFormatChoice) -> Reply:
    guild = TOURNAMENT_GUILD
    result = await api.tournament(
        region=guild.region,
        realm=guild.realm,
        guild=guild.name,
        tournament_format=tournament_format,
    )
    title = f"Tournament · {result.guild_name}"
    summary = f"{result.season} · lowest rating: {TOURNAMENT_MIN_SCORE}"
    filled = [category for category in result.categories if category.entries]
    if not filled:
        return Reply(title, ("Nothing found.",))
    # One page per role: its header and its best players.
    pages = [tournament_page(category) for category in filled]
    return Reply(title, tuple(pages), summary)
