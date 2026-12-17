"""What the bot answers: data from the API turned into pages of text.

Nothing here talks to Discord, so it can be tested without a token or a connection.
Guild and boss names are user-provided data and are always escaped before being shown.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
from typing import Literal

from discord.utils import escape_markdown

from app.bots.discord_bot.api import ApiClient
from app.bots.discord_bot.constants import (
    ALL_GUILDS_WORD,
    EMBED_TOTAL_LIMIT,
    MAX_DESCRIPTION,
    MAX_EMBEDS,
    MAX_LINES,
    MORE_NOTE_RESERVE,
    NO_GUILD_WORD,
    TOP_MARKER,
    TOURNAMENT_GUILD,
    UWF_PAD_WIDTH,
)
from app.modules.wow.constants import TOURNAMENT_MIN_SCORE
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.raids import LETTER_OF_DIFFICULTY, RaidDifficulty
from app.modules.wow.schemas import RankedCharacterRead, UwfKillRead
from app.modules.wow.specs import (
    CLASS_SPECS,
    UnknownClassError,
    UnknownSpecError,
    canonical_class,
    spec_index,
)

ABOUT_US_URL = "https://youtu.be/xvpVTd1gt5Q"
RULES_URL = (
    "https://cdn.discordapp.com/attachments/786720808788688918/1202356554523742289/image.png"
    "?ex=65e8d84d&is=65d6634d&hm=dee787e24cb77005a58568556547af37a24fe98bfcb11c1f6ecabc1bf72842ff&"
)
SOURCE_URL = "https://github.com/CemXokenc/uawowguilds"

HELP_TEXT = f"""**/guilds** - Raid progress ranking of our guilds: bosses, world rank, pulls, \
best %. Refreshed every 20 minutes in the evening (20:00-03:00), the rest of the day you see \
the last result.
- `raid`: which raid (default: the current one)
- `limit`: how many guilds to show (default: all, in pages)
- {TOP_MARKER} marks the guilds that cleared the whole raid on mythic

**/uwf** - Ukrainian World First: raid ranking history of Ukrainian guilds.
- `view`: `results` (default), `champions` (guilds that finished 1st at least once) \
or `stats` (every guild that appeared in the rankings)
- `expansion`: only one expansion, e.g. Midnight (all its seasons are shown at once, season 1 \
on top)
- `season`: only one season number

**/rank** - Mythic+ ranking of the characters we track.
- `top`: how many to show, `rio`: the lowest rating to show
- `guilds`: `all`, or names separated by commas (`none` adds characters without a guild)
- `class`, `spec`: only this class / specialization (the spec needs the class)
- `role`: sort by the overall, DPS, healer or tank rating
- {TOP_MARKER} marks the players whose overall rating is in the top 0.1% of their region

**/tournament** - The best players of {TOURNAMENT_GUILD.name} per role.
- `format`: group the players as Tank / Healer / DPS, or split DPS into melee and ranged
- `top`: how many players to show in each list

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
    # True: every page is its own embed of ONE message and there are no buttons.
    all_at_once: bool = False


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


async def guilds_reply(
    api: ApiClient, *, raid: str | None = None, limit: int, now: datetime | None = None
) -> Reply:
    """The raid progress ranking of our guilds (the data is refreshed by the worker)."""
    result = await api.raid_progress(raid=raid, limit=limit)
    title = f"Guilds · {result.raid.name}"
    if not result.entries:
        return Reply(title, ("No guild has progress in this raid yet.",))
    lines = []
    for number, entry in enumerate(result.entries, start=1):
        letter = LETTER_OF_DIFFICULTY[RaidDifficulty(entry.difficulty)]
        parts = [
            f"{number}. **{escape_markdown(entry.guild_name)}**",
            escape_markdown(entry.realm_name),
            f"{entry.bosses_killed}/{entry.bosses_total} {letter}",
        ]
        if entry.world_rank:
            parts.append(f"{entry.world_rank} rank")
        if entry.pulls:
            parts.append(f"{entry.pulls} pulls")
        if entry.best_percent is not None:
            parts.append(f"{entry.best_percent:g}% best")
        line = ", ".join(parts)
        cleared = (
            entry.difficulty == RaidDifficulty.MYTHIC and entry.bosses_killed == entry.bosses_total
        )
        # At the end of the line, like in /rank: a mythic full clear of the raid.
        lines.append(f"{line} {TOP_MARKER}" if cleared else line)
    footer = [f"Showing {len(lines)} of {result.total}"] if result.total > len(lines) else []
    if result.updated_at is not None:
        footer.append(f"Updated {age_text(result.updated_at, now or datetime.now(UTC))}")
    return Reply(title, tuple(paginate(lines)), " · ".join(footer) or None)


def age_text(then: datetime, now: datetime) -> str:
    """How long ago something happened: "just now", "12 min ago", "3 h ago", "2 d ago"."""
    minutes = max(int((now - then).total_seconds() // 60), 0)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 24 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} d ago"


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
        if expansion is not None and len(seasons) <= MAX_EMBEDS:
            return _expansion_reply(title, seasons)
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
    pages = tuple(_season_page(rows, limit) + padding for rows in seasons)
    return Reply(title, pages, summary, all_at_once=True)


def _season_header(first: UwfKillRead) -> str:
    return (
        f"**{escape_markdown(first.expansion)} · Season {first.season}** - "
        f"{escape_markdown(first.boss)}"
    )


def _season_pages(rows: Sequence[UwfKillRead]) -> list[str]:
    return paginate(_season_lines(rows), header=_season_header(rows[0]))


def _season_page(rows: Sequence[UwfKillRead], limit: int) -> str:
    return fit_lines(_season_header(rows[0]), _season_lines(rows), limit)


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


def _season_lines(rows: Sequence[UwfKillRead]) -> list[str]:
    lines = []
    for place, kill in enumerate(rows, start=1):
        parts = [
            f"{place}. **{escape_markdown(kill.guild_name)}**",
            escape_markdown(kill.realm_name),
        ]
        if kill.progress:
            parts.append(escape_markdown(kill.progress))
        parts.append(f"{kill.world_rank} rank")
        if kill.pulls:
            parts.append(f"{kill.pulls} pulls")
        line = ", ".join(parts)
        if kill.renamed_to_name:
            line += f" → {escape_markdown(kill.renamed_to_name)}"
            if kill.renamed_to_realm_name:
                line += f", {escape_markdown(kill.renamed_to_realm_name)}"
        lines.append(line)
    return lines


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


RankRole = Literal["all", "dps", "healer", "tank"]


async def rank_reply(
    api: ApiClient,
    *,
    top: int,
    guilds: str = ALL_GUILDS_WORD,
    class_name: str | None = None,
    spec: str | None = None,
    role: RankRole = "all",
    min_score: int,
) -> Reply:
    title = "Mythic+ ranking"
    canonical: str | None = None
    try:
        canonical = canonical_class(class_name) if class_name else None
        if spec:
            if canonical is None:
                return Reply(title, ("Choose a class to filter by a spec.",))
            spec_index(canonical, spec)  # only to check it
    except (UnknownClassError, UnknownSpecError) as error:
        specs = ", ".join(s.name for s in CLASS_SPECS.get(canonical or "", ()))
        hint = f" Specs of {canonical}: {specs}." if canonical and specs else ""
        message = str(error)
        return Reply(title, (f"{message[0].upper()}{message[1:]}.{hint}",))

    names = [name.strip() for name in guilds.split(",") if name.strip()]
    guildless = any(name.casefold() == NO_GUILD_WORD for name in names)
    names = [n for n in names if n.casefold() not in (NO_GUILD_WORD, ALL_GUILDS_WORD)]

    ranking = await api.ranking(
        guilds=names,
        guildless=guildless,
        class_name=canonical,
        spec=spec or None,
        role=role,
        min_score=min_score,
        limit=top,
    )
    if not ranking.entries:
        return Reply(title, ("Nothing found. Check the guild names or lower the minimal rating.",))
    shown_score = (spec or "").strip() or role
    lines = [
        _ranked_line(number, entry, shown_score)
        for number, entry in enumerate(ranking.entries, start=1)
    ]
    header = (
        f"Top {top} · Class: {canonical or 'all'}"
        + (f" · Spec: {spec.strip()}" if spec else f" · Role: {role}")
        + f" · Guilds: {guilds.strip()} · RIO ≥ {min_score}"
    )
    cutoffs = ", ".join(
        f"{region.upper()} {score:g}" for region, score in sorted(ranking.cutoffs.items())
    )
    summary = f"{ranking.season} · {TOP_MARKER} top 0.1% by overall rating" + (
        f": {cutoffs}" if cutoffs else ""
    )
    return Reply(title, tuple(paginate(lines, header=escape_markdown(header))), summary)


def _ranked_line(number: int, entry: RankedCharacterRead, shown_score: str) -> str:
    guild = escape_markdown(entry.guild_name) if entry.guild_name else "no guild"
    realm = escape_markdown(entry.realm_name)
    playing = " ".join(part for part in (entry.active_spec, entry.class_name) if part)
    line = (
        f"{number}. **{escape_markdown(entry.name)}** ({guild}, {realm}) - "
        f"{escape_markdown(playing)} - RIO {escape_markdown(shown_score)}: {entry.score:.1f}"
    )
    # At the end of the line, so that the columns of the list stay in place.
    return f"{line} {TOP_MARKER}" if entry.in_top_cutoff else line


TournamentFormatChoice = Literal["three_roles", "four_roles"]

TOURNAMENT_SEPARATOR = "\n\n"  # a blank line between the lists of a tournament

_TOURNAMENT_LABELS = {
    "tank": "Tanks",
    "healer": "Healers",
    "dps": "DPS",
    "melee": "Melee DPS",
    "ranged": "Ranged DPS",
}


async def tournament_reply(
    api: ApiClient, *, top: int, tournament_format: TournamentFormatChoice
) -> Reply:
    guild = TOURNAMENT_GUILD
    result = await api.tournament(
        region=guild.region,
        realm=guild.realm,
        guild=guild.name,
        tournament_format=tournament_format,
        top=top,
    )
    title = f"Tournament · {result.guild_name}"
    summary = f"{result.season} · lowest rating: {TOURNAMENT_MIN_SCORE}"
    filled = [category for category in result.categories if category.entries]
    if not filled:
        return Reply(title, ("Nothing found.",))
    # All lists are ONE embed (one background); they share its description.
    budget = (MAX_DESCRIPTION - len(TOURNAMENT_SEPARATOR) * (len(filled) - 1)) // len(filled)
    sections = []
    for category in filled:
        lines = [
            f"{number}. {escape_markdown(entry.name)} - "
            f"{escape_markdown(' '.join(p for p in (entry.active_spec, entry.class_name) if p))}"
            f" - {entry.score:.1f}"
            for number, entry in enumerate(category.entries, start=1)
        ]
        header = f"**{_TOURNAMENT_LABELS[category.key]}**"
        sections.append(fit_lines(header, lines, budget))
    return Reply(title, (TOURNAMENT_SEPARATOR.join(sections),), summary)
