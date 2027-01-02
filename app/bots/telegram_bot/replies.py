"""What the bot answers: data from the API turned into pages of Telegram HTML.

Nothing here talks to Telegram, so it can be tested without a token or a connection.
Guild and boss names are user-provided data and are always escaped before being shown.
A line is never cut in the middle: a half of an HTML tag would make Telegram reject the message.
"""

import html
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from itertools import groupby
from typing import Literal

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
from app.bots.telegram_bot.constants import (
    MAX_LINES,
    MAX_MESSAGE_LENGTH,
    MAX_SEPARATE_MESSAGES,
    MORE_NOTE_RESERVE,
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

UwfView = Literal["results", "champions", "stats"]
RankRole = Literal["all", "dps", "healer", "tank"]
TournamentFormatChoice = Literal["three_roles", "four_roles"]

# What a command accepts for an option with a fixed set of values.
UWF_VIEWS: tuple[UwfView, ...] = ("results", "champions", "stats")
RANK_ROLES: tuple[RankRole, ...] = ("all", "dps", "healer", "tank")
# `format` of /tournament: what the user types -> what the API takes.
TOURNAMENT_FORMATS: dict[str, TournamentFormatChoice] = {
    "3": "three_roles",
    "4": "four_roles",
    "three_roles": "three_roles",
    "four_roles": "four_roles",
}


def link(text: str, url: str) -> str:
    return f'<a href="{html.escape(url)}">{esc(text)}</a>'


UWF_TITLE = "Ukrainian World First"


def esc(text: str) -> str:
    """Escape data for the HTML mode of Telegram."""
    return html.escape(text, quote=False)


_LINKS = "\n".join(
    f'<a href="{html.escape(url)}">{esc(label)}</a>' for label, url in project_links()
)

START_TEXT = """Hi! I show the Mythic+ ranking and the raid progress of Ukrainian WoW guilds.

Try /guilds or /rank. All commands are in /help."""

HELP_TEXT = f"""<b>/guilds</b> - Raid progress ranking of our guilds: bosses, world rank, pulls, \
best %. Refreshed every 20 minutes in the evening (20:00-03:00), the rest of the day you see \
the last result.
- <code>version</code>: <code>retail</code> (default) or <code>forever</code> (WoW Forever: one
  table per tier)
- <code>tier</code>: WoW Forever only (default: the newest one somebody has a kill in)
- <code>raid</code>: which raid, retail only, its name or slug (default: the current one)
- {TOP_MARKER} marks the guilds that cleared the whole raid on mythic (Forever: every boss of
  the tier)

<b>/uwf</b> - Ukrainian World First: raid ranking history of Ukrainian guilds.
- <code>view</code>: <code>results</code> (default), <code>champions</code> (a medal table: how \
many times a guild finished 1st, 2nd and 3rd) or <code>stats</code> (every guild that appeared in \
the rankings, the best place first)
- <code>expansion</code>: only one expansion, e.g. Midnight (one message per season, season 1 first)
- <code>season</code>: only one season number

<b>/rank</b> - Mythic+ ranking of the characters we track.
- <code>guilds</code>: <code>all</code>, or names separated by commas (<code>none</code> adds \
characters without a guild)
- <code>class</code>, <code>spec</code>: only this class / specialization (the spec needs the class)
- <code>role</code>: sort by the <code>all</code> (overall), <code>dps</code>, <code>healer</code> \
or <code>tank</code> rating
- {TOP_MARKER} marks the players whose overall rating is in the top 0.1% of their region
- {SILVER_MARKER} marks those in the top 1% (but not in the top 0.1%)

<b>/tournament</b> - The best players of {esc(TOURNAMENT_GUILD.name)} per role.
- <code>format</code>: <code>3</code> = Tank / Healer / DPS, <code>4</code> = Tank / Healer / \
Melee DPS / Ranged DPS

Options are written as name=value, for example:
<code>/rank class=mage spec=frost role=dps guilds=Some Guild,none</code>

<b>/help</b> - Information about the available commands.

Powered by {esc(POWERED_BY)}

{_LINKS}"""


@dataclass(frozen=True)
class Reply:
    title: str  # plain text
    pages: tuple[str, ...]  # HTML, already escaped
    summary: str | None = None  # plain text, shown under every page
    # True: every page is its own message and there are no buttons.
    separate: bool = False
    # A list too long to fetch at once: `pages` holds only the first page and a click on a page
    # button loads another one.
    load_page: Callable[[int], Awaitable[str]] | None = None
    total_pages: int = 0  # set together with load_page

    @property
    def page_count(self) -> int:
        return self.total_pages or len(self.pages)


def _frame(title: str, body: str, summary: str | None) -> str:
    parts = [f"<b>{esc(title)}</b>", body]
    if summary:
        parts.append(f"<i>{esc(summary)}</i>")
    return "\n\n".join(parts)


def render_page(reply: Reply, index: int, text: str | None = None) -> str:
    """The text of one message: the title, the page and the summary.

    `text` is the page itself when it was loaded on a click and is not in `reply.pages`.
    """
    return _frame(reply.title, reply.pages[index] if text is None else text, reply.summary)


def render_separate(reply: Reply) -> list[str]:
    """One message per page: the title on the first one, the summary on the last one."""
    last = len(reply.pages) - 1
    texts = []
    for index, page in enumerate(reply.pages):
        parts = [f"<b>{esc(reply.title)}</b>"] if index == 0 else []
        parts.append(page)
        if index == last and reply.summary:
            parts.append(f"<i>{esc(reply.summary)}</i>")
        texts.append("\n\n".join(parts))
    return texts


def _room(title: str, summary: str | None) -> int:
    """How many characters of a message are left for the page after the title and the summary."""
    return MAX_MESSAGE_LENGTH - len(_frame(title, "", summary))


def paginate(lines: Sequence[str], *, header: str = "", room: int) -> list[str]:
    """Join lines into pages of at most `room` characters and MAX_LINES lines.

    The header is repeated on every page.
    """
    prefix = f"{header}\n" if header else ""
    limit = room - len(prefix)
    pages: list[list[str]] = []
    size = 0
    for line in lines:
        # +1 is the newline that joins this line to the page.
        if not pages or len(pages[-1]) >= MAX_LINES or size + 1 + len(line) > limit:
            pages.append([line])
            size = len(line)
        else:
            pages[-1].append(line)
            size += 1 + len(line)
    return [prefix + "\n".join(page) for page in pages]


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


async def _resolve_raid(api: ApiClient, text: str) -> str | Reply:
    """The slug of the raid the user named (by name or by slug), or an answer listing the raids."""
    wanted = text.strip().casefold()
    raids = await api.raids()
    for raid in raids:
        if wanted in (raid.slug.casefold(), raid.name.casefold()):
            return raid.slug
    known = ", ".join(esc(raid.name) for raid in reversed(raids))  # the newest raid first
    return Reply("Guilds", (f"Unknown raid. Raids: {known}.",))


def guild_line(number: int, entry: RaidProgressEntryRead) -> str:
    letter = LETTER_OF_DIFFICULTY[RaidDifficulty(entry.difficulty)]
    url = guild_url(entry.region, entry.realm_slug, entry.guild_name)
    name = link(entry.guild_name, url)
    cleared = (
        entry.difficulty == RaidDifficulty.MYTHIC and entry.bosses_killed == entry.bosses_total
    )
    # In front of the name: a mythic full clear of the raid is the guild's own achievement.
    marker = f"{TOP_MARKER} " if cleared else ""
    parts = [
        f"{number}. {marker}<b>{name}</b>",
        esc(entry.realm_name),
        f"{entry.bosses_killed}/{entry.bosses_total} {letter}",
    ]
    if entry.world_rank:
        parts.append(f"{entry.world_rank} rank")
    if entry.pulls:
        parts.append(f"{entry.pulls} pulls")
    if entry.best_percent is not None:
        parts.append(f"{entry.best_percent:g}% best")
    return ", ".join(parts)


def forever_guild_line(entry: ForeverProgressEntryRead, raids: Sequence[ForeverRaidRead]) -> str:
    url = forever_guild_url(entry.region, entry.ruleset, entry.guild)
    marker = f"{TOP_MARKER} " if entry.cleared else ""
    parts = [f"{entry.place}. {marker}<b>{link(entry.guild, url)}</b>"]
    parts.extend(esc(part) for part in forever_details(entry, raids))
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
    return Reply(title, tuple(paginate(lines, room=_room(title, summary))), summary)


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
    slug: str | None = None
    if raid is not None:
        resolved = await _resolve_raid(api, raid)
        if isinstance(resolved, Reply):
            return resolved
        slug = resolved
    result = await api.raid_progress(raid=slug, limit=limit)
    title = f"Guilds · {result.raid.name}"
    if not result.entries:
        return Reply(title, ("No guild has progress in this raid yet.",))
    lines = [guild_line(number, entry) for number, entry in enumerate(result.entries, start=1)]
    footer = [f"Showing {len(lines)} of {result.total}"] if result.total > len(lines) else []
    if result.updated_at is not None:
        footer.append(f"Updated {age_text(result.updated_at, now or datetime.now(UTC))}")
    summary = " · ".join(footer) or None
    pages = paginate(lines, room=_room(title, summary))
    return Reply(title, tuple(pages), summary)


async def uwf_reply(
    api: ApiClient,
    *,
    view: UwfView = "results",
    expansion: str | None = None,
    season: int | None = None,
) -> Reply:
    kills = await api.uwf_kills(game_version=DEFAULT_VERSION.value)
    kills = filter_kills(kills, expansion=expansion, season=season)
    if not kills:
        return Reply(UWF_TITLE, ("Nothing found.",))

    seasons = group_seasons(kills)
    if view == "results":
        return results_reply(UWF_TITLE, seasons, one_expansion=expansion is not None)
    if view == "champions":
        title = f"{UWF_TITLE} · Champions"
        return lines_reply(title, [champion_line(row) for row in medal_table(seasons)])
    title = f"{UWF_TITLE} · Guild statistics"
    return lines_reply(title, [stats_line(row) for row in statistics(seasons)])


def filter_kills(
    kills: list[UwfKillRead], *, expansion: str | None, season: int | None
) -> list[UwfKillRead]:
    if expansion is not None:
        wanted = expansion.strip().casefold()
        kills = [k for k in kills if k.expansion.casefold() == wanted]
    if season is not None:
        kills = [k for k in kills if k.season == season]
    return kills


def group_seasons(kills: Sequence[UwfKillRead]) -> list[list[UwfKillRead]]:
    # The API returns seasons in chronological order, the best world rank first in each.
    return [list(rows) for _, rows in groupby(kills, key=lambda k: (k.expansion, k.season))]


def results_reply(
    title: str, seasons: Sequence[Sequence[UwfKillRead]], *, one_expansion: bool
) -> Reply:
    if one_expansion and len(seasons) <= MAX_SEPARATE_MESSAGES:
        return _expansion_reply(title, seasons)
    summary = "Newest season first"
    room = _room(title, summary)
    pages = [page for rows in reversed(seasons) for page in _season_pages(rows, room)]
    return Reply(title, tuple(pages), summary)


def champion_line(row: MedalRow) -> str:
    return (
        f"{row.number}. <b>{link(row.guild_name, row.url)}</b> - "
        f"{medals_text(row.gold, row.silver, row.bronze)}"
    )


def stats_line(row: StatsRow) -> str:
    return (
        f"{row.number}. <b>{link(row.guild_name, row.url)}</b> - "
        f"best place: {row.best_place}, cutting edges: {row.entries}"
    )


def lines_reply(title: str, lines: Sequence[str], summary: str | None = None) -> Reply:
    """A list as pages that fit a message."""
    return Reply(title, tuple(paginate(lines, room=_room(title, summary))), summary)


def _expansion_reply(title: str, seasons: Sequence[Sequence[UwfKillRead]]) -> Reply:
    """All seasons of one expansion, one message per season, the first season first.

    The API orders seasons by when they were imported, so the order is made explicit here.
    """
    seasons = sorted(seasons, key=lambda rows: rows[0].season)
    summary = "Oldest season first"
    limit = _room(title, summary)
    pages = tuple(_season_message(rows, limit) for rows in seasons)
    return Reply(title, pages, summary, separate=True)


def _season_message(rows: Sequence[UwfKillRead], limit: int) -> str:
    """One season as one message. The links are long and never push a result out."""
    header = _season_header(rows[0])
    text = "\n".join([header, *_season_lines(rows)])
    if len(text) <= limit:
        return text
    return fit_lines(header, _season_lines(rows, links=False), limit)


def _season_header(first: UwfKillRead) -> str:
    return f"<b>{esc(first.expansion)} · Season {first.season}</b> - {esc(first.boss)}"


def _season_pages(rows: Sequence[UwfKillRead], room: int) -> list[str]:
    return paginate(_season_lines(rows), header=_season_header(rows[0]), room=room)


def _season_lines(rows: Sequence[UwfKillRead], *, links: bool = True) -> list[str]:
    lines = []
    for place, kill in enumerate(rows, start=1):
        # A renamed guild gets the link on the new name: the old page is gone.
        name = (
            link(kill.guild_name, kill_url(kill))
            if links and kill.renamed_to_name is None
            else esc(kill.guild_name)
        )
        parts = [f"{place}. <b>{name}</b>", esc(kill.realm_name)]
        if kill.progress:
            parts.append(esc(kill.progress))
        parts.append(f"{kill.world_rank} rank")
        if kill.pulls:
            parts.append(f"{kill.pulls} pulls")
        line = ", ".join(parts)
        if kill.renamed_to_name:
            new_name = (
                link(kill.renamed_to_name, kill_url(kill)) if links else esc(kill.renamed_to_name)
            )
            line += f" → {new_name}"
            if kill.renamed_to_realm_name:
                line += f", {esc(kill.renamed_to_realm_name)}"
        lines.append(line)
    return lines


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
        return Reply(title, (esc(check.error),))
    canonical = check.class_name
    guild_filter = parse_guilds(guilds)
    shown_score = (spec or "").strip() or role
    header = esc(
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
    room = _room(title, summary)

    def text_of(ranking: RankingRead, index: int) -> str:
        """One page of the API as one message: without the links when they do not fit."""
        start = index * RANKING_DEFAULT_LIMIT + 1
        for links in (True, False):
            lines = [
                ranked_line(number, entry, shown_score, links=links)
                for number, entry in enumerate(ranking.entries, start=start)
            ]
            pages = paginate(lines, header=header, room=room)
            if len(pages) == 1:
                return pages[0]
        return fit_lines(header, lines, room)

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
    guild = esc(entry.guild_name) if entry.guild_name else "no guild"
    realm = esc(entry.realm_name)
    playing = " ".join(part for part in (entry.active_spec, entry.class_name) if part)
    url = character_url(entry.region, entry.realm_slug, entry.name)
    name = link(entry.name, url) if links else esc(entry.name)
    line = (
        f"{number}. <b>{name}</b> ({guild}, {realm}) - "
        f"{esc(playing)} - RIO {esc(shown_score)}: {entry.score:.1f}"
        f"{weekly_gain_suffix(entry)}"
    )
    # At the end of the line, so that the columns of the list stay in place.
    marker = cutoff_marker(entry)
    return f"{line} {marker}" if marker else line


ASSISTANT_START = "You can also just write your question here in your own words."
ASSISTANT_NOTICE = (
    "<i>Your messages to the assistant are processed by cloud AI models and are stored.</i>"
)
ASSISTANT_HELP = f"""<b>Free text</b> - in this private chat you can ask in your own words, \
in Ukrainian too, without commands. You can ask about:
- Mythic+ ranking by class, spec, role, guild or character name: <code>топ 10 анхолі дк</code>
- The score needed for the top 0.1% and 1%: <code>який катоф на 0.1?</code>
- Raid progress of guilds, Cutting Edge, world rank: <code>гільдії з кромкою</code>
- The tournament of our guild: <code>топ 3 кожної ролі в турнірі</code>
- Ukrainian World First history: <code>хто найчастіше вигравав UWF?</code>
Current season only, no filter by realm or region.
{ASSISTANT_NOTICE}"""

_TOURNAMENT_LABELS = {
    "tank": "Tanks",
    "healer": "Healers",
    "dps": "DPS",
    "melee": "Melee DPS",
    "ranged": "Ranged DPS",
}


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
    pages = tuple(tournament_page(category) for category in filled)
    return Reply(title, pages, summary)


def tournament_page(category: TournamentCategoryRead) -> str:
    lines = [
        f"{number}. {esc(entry.name)} - "
        f"{esc(' '.join(p for p in (entry.active_spec, entry.class_name) if p))}"
        f" - {entry.score:.1f}"
        for number, entry in enumerate(category.entries, start=1)
    ]
    header = f"<b>{_TOURNAMENT_LABELS[category.key]}</b>"
    return "\n".join([header, *lines])
