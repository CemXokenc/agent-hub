"""An answer of the assistant -> a Reply of the bot.

The model picks a tool and its arguments, the service sends the data, we render it. The title
says what was understood, so that a wrong pick is visible. Nothing here talks to Discord or
asks the API again: the page buttons turn the rows that came with the answer.

The website and the Telegram bot render the same answers on their own: rendering is not shared.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from discord.utils import escape_markdown
from pydantic import TypeAdapter

from app.bots.common.constants import TOURNAMENT_GUILD
from app.bots.common.helpers import age_text, cutoff_summary
from app.bots.discord_bot.constants import MAX_DESCRIPTION, MAX_TITLE
from app.bots.discord_bot.replies import (
    Reply,
    champion_line,
    guild_line,
    paginate,
    ranked_line,
    results_reply,
    stats_line,
    tournament_page,
)
from app.modules.wow.guild_filters import filter_guilds
from app.modules.wow.name_search import name_notes
from app.modules.wow.rank_filters import RankFilter, parse_rank_filter
from app.modules.wow.realms import display_realm_name
from app.modules.wow.schemas import RaidProgressRead, RankingRead, TournamentRead, UwfKillRead
from app.modules.wow.uwf_views import medal_table, statistics
from app.orchestrator.constants import (
    TOOL_CUTOFFS,
    TOOL_GUILDS,
    TOOL_RANK,
    TOOL_TOURNAMENT,
    TOOL_UWF,
)
from app.orchestrator.schemas import ChatResponse

logger = logging.getLogger(__name__)

ASSISTANT_TITLE = "Assistant"
UNREADABLE_ANSWER = "The assistant gave an answer the bot cannot show."

_TOURNAMENT_FORMAT_LABELS = {
    "three_roles": "Tank / Healer / DPS",
    "four_roles": "Tank / Healer / Melee DPS / Ranged DPS",
}
_UWF_VIEW_LABELS = {"results": "results", "champions": "champions", "stats": "guild statistics"}

_kills = TypeAdapter(list[UwfKillRead])


def _message(title: str, text: str, summary: str | None = None) -> Reply:
    return Reply(title, (escape_markdown(text)[:MAX_DESCRIPTION],), summary)


def _lines(title: str, lines: list[str], summary: str | None = None) -> Reply:
    return Reply(title, tuple(paginate(lines)), summary)


def _guilds(args: Mapping[str, Any], data: Any) -> Reply:
    progress = RaidProgressRead.model_validate(data)
    names = tuple(args.get("guilds") or ())
    cutting_edge = bool(args.get("cutting_edge"))
    max_world_rank: int | None = args.get("max_world_rank")
    limit: int | None = args.get("limit")
    found = filter_guilds(
        progress.entries,
        names=names,
        cutting_edge=cutting_edge,
        max_world_rank=max_world_rank,
    )
    chosen = []
    if names:
        chosen.append("guilds: " + ", ".join(names))
    if cutting_edge:
        chosen.append("with Cutting Edge")
    if max_world_rank is not None:
        chosen.append(f"world top {max_world_rank}")
    if limit is not None:
        chosen.append(f"top {limit}")
    title = "; ".join([f"Guilds · {progress.raid.name}", *chosen])
    filtered = bool(names or cutting_edge or max_world_rank is not None)
    rows = found[:limit]  # None: all of them, the buttons turn the pages
    if not rows:
        return _message(
            title,
            "No guild matches. Check the guild names and the filters."
            if filtered
            else "No guild has progress in this raid yet.",
        )
    footer = [f"Showing {len(rows)} of {len(found) if filtered else progress.total}"]
    if filtered and progress.total > len(progress.entries):
        footer.append(f"only the first {len(progress.entries)} guilds were checked")
    if progress.updated_at is not None:
        footer.append(f"Updated {age_text(progress.updated_at, datetime.now(UTC))}")
    lines = [guild_line(number, entry) for number, entry in rows]
    return _lines(title, lines, " · ".join(footer))


def _shown_score(filters: RankFilter) -> str:
    """What the score in a line is: a spec, a role, the overall one or the best of several."""
    columns = {name for names in filters.score_columns().values() for name in names}
    if columns <= {"score_all"}:
        return "all"
    if len(columns) == 1:
        if len(filters.specs) == 1 and len(filters.class_names) == 1:
            return filters.specs[0][1]
        if not filters.specs and len(filters.roles) == 1:
            return filters.roles[0].value
    return "best"


def _rank(args: Mapping[str, Any], data: Any) -> Reply:
    result = RankingRead.model_validate(data)
    filters = parse_rank_filter(
        args.get("class_names") or (), args.get("specs") or (), args.get("roles") or ()
    )
    guilds = list(args.get("guilds") or ())
    if args.get("guildless"):
        guilds.append("no guild")
    character_names = tuple(args.get("character_names") or ())
    realms = [display_realm_name(slug) for slug in args.get("realms") or ()]
    limit: int | None = args.get("limit")
    chosen = []
    if filters.class_names:
        chosen.append("classes: " + ", ".join(filters.class_names))
    if filters.specs:
        chosen.append("specs: " + ", ".join(f"{spec} {owner}" for owner, spec in filters.specs))
    if filters.roles:
        chosen.append("roles: " + ", ".join(role.value for role in filters.roles))
    if guilds:
        chosen.append("guilds: " + ", ".join(guilds))
    if realms:
        chosen.append("realms: " + ", ".join(realms))
    if character_names:
        chosen.append("character: " + " / ".join(character_names))
    if args.get("best_per_class"):
        chosen.append("the best of every class")
    if limit is not None:
        chosen.append(f"top {limit}")
    best_only = bool(args.get("best_only"))
    if best_only:
        chosen.append("the highest score only")
    title = "Mythic+ ranking · " + ("; ".join(chosen) or "all characters")
    entries = result.leaders() if best_only else result.entries[:limit]
    if not entries:
        if character_names:
            text = "No character with this or a similar name is in the ranking."
        elif filters.class_names and not filters.score_columns():
            text = "No spec of these classes has this role."
        elif realms:
            text = "Nothing found. Check the realm name and the other filters."
        else:
            text = "Nothing found. Check the guild names and the filters."
        return _message(title, text)

    counted = "the highest score of" if best_only else f"{len(entries)} of"
    footer = [f"{counted} {result.total} characters"]
    # /rank cannot search by name or realm, and it has no "best of every class".
    unsupported = character_names or realms or args.get("best_per_class")
    if result.total > len(entries) and not unsupported:
        footer.append("/rank pages through the whole ranking")
    if character_names:
        # Everyone who was compared, not only the winner.
        searched = result.entries if best_only else entries
        shown = [entry.name for entry in searched]
        notes = name_notes(character_names, shown, complete=result.total <= len(searched))
        footer.extend(notes)
    summary = "\n".join([" · ".join(footer), cutoff_summary(result)])
    score = _shown_score(filters)
    lines = [ranked_line(number, entry, score) for number, entry in enumerate(entries, start=1)]
    return _lines(title, lines, summary)


def _cutoffs(args: Mapping[str, Any], data: Any) -> Reply:
    result = RankingRead.model_validate(data)
    title = "Mythic+ score cutoffs"
    if not (result.cutoffs or result.silver_cutoffs):
        return _message(title, "The cutoffs are not known yet.")
    return _message(title, cutoff_summary(result))


def _tournament(args: Mapping[str, Any], data: Any) -> Reply:
    result = TournamentRead.model_validate(data)
    chosen = args.get("tournament_format") or "three_roles"
    limit: int | None = args.get("limit")
    top = f", top {limit}" if limit is not None else ""
    title = f"Tournament · {TOURNAMENT_GUILD.name}: {_TOURNAMENT_FORMAT_LABELS[chosen]}{top}"
    pages = tuple(
        tournament_page(category.model_copy(update={"entries": category.entries[:limit]}))
        for category in result.categories
        if category.entries
    )
    if not pages:
        return _message(title, "Nothing found.")
    return Reply(title, pages, result.season)


def _uwf(args: Mapping[str, Any], data: Any) -> Reply:
    view = args.get("view") or "results"
    expansion: str | None = args.get("expansion")
    season: int | None = args.get("season")
    guild: str | None = args.get("guild")
    parts = [_UWF_VIEW_LABELS[view]]
    if expansion:
        parts.append(expansion)
    if season is not None:
        parts.append(f"season {season}")
    if guild:
        parts.append(guild)
    title = "Ukrainian World First · " + ", ".join(parts)
    kills = _kills.validate_python(data)
    if expansion is not None:
        wanted_expansion = expansion.strip().casefold()
        kills = [k for k in kills if k.expansion.casefold() == wanted_expansion]
    if season is not None:
        kills = [k for k in kills if k.season == season]
    if not kills:
        return _message(title, "Nothing found.")
    # The API returns seasons in chronological order, the best world rank first in each.
    seasons = [list(rows) for _, rows in groupby(kills, key=lambda k: (k.expansion, k.season))]
    if view == "results":
        return results_reply(title, seasons, one_expansion=expansion is not None)

    # The guild is picked after the table is built: the places are among all guilds.
    def wanted(name: str) -> bool:
        return not guild or name.casefold() == guild.casefold()

    if view == "champions":
        lines = [champion_line(row) for row in medal_table(seasons) if wanted(row.guild_name)]
        missing = "This guild is not in the medal table."
    else:
        lines = [stats_line(row) for row in statistics(seasons) if wanted(row.guild_name)]
        missing = "This guild has no UWF results. Check the name."
    if not lines:
        return _message(title, missing)
    return _lines(title, lines)


_BUILDERS: dict[str, Callable[[Mapping[str, Any], Any], Reply]] = {
    TOOL_GUILDS: _guilds,
    TOOL_RANK: _rank,
    TOOL_CUTOFFS: _cutoffs,
    TOOL_TOURNAMENT: _tournament,
    TOOL_UWF: _uwf,
}


def build_reply(response: ChatResponse) -> Reply:
    if response.kind != "tool":
        return _message(ASSISTANT_TITLE, response.text or "")
    try:
        reply = _BUILDERS[response.tool or ""](response.args or {}, response.data)
    except (KeyError, TypeError, ValueError):  # ValueError: also pydantic's ValidationError
        # Without the data: only the tool, the bot and the service are out of step.
        logger.warning("Cannot show the answer of the tool %r", response.tool)
        return _message(ASSISTANT_TITLE, UNREADABLE_ANSWER)
    # A title repeats the words of the question (names): it can be longer than Discord takes.
    return replace(reply, title=escape_markdown(reply.title)[:MAX_TITLE])
