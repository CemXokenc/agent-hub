"""An answer of the assistant -> what the chat page renders.

The model picks a tool and its arguments, we render the data. The line `understood` says what was
asked for, so that a wrong pick is visible.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urlencode

from pydantic import TypeAdapter

from app.modules.wow.constants import RANKING_MAX_LIMIT, TOURNAMENT_DEFAULT_TOP
from app.modules.wow.guild_filters import filter_guilds
from app.modules.wow.name_search import name_notes
from app.modules.wow.rank_filters import parse_rank_filter
from app.modules.wow.realms import display_realm_name
from app.modules.wow.schemas import RaidProgressRead, RankingRead, TournamentRead, UwfKillRead
from app.modules.wow.uwf_views import MedalRow, StatsRow, medal_table, statistics
from app.orchestrator.constants import (
    TOOL_CUTOFFS,
    TOOL_GUILDS,
    TOOL_RANK,
    TOOL_TOURNAMENT,
    TOOL_UWF,
)
from app.orchestrator.schemas import ChatResponse
from app.web import uwf
from app.web.constants import (
    CHAT_MAX_ROWS,
    NO_GUILD_WORD,
    TOURNAMENT_CATEGORY_LABELS,
    TOURNAMENT_DEFAULT_FORMAT,
    TOURNAMENT_FORMATS,
    TOURNAMENT_GUILD,
    UWF_DEFAULT_VIEW,
    UWF_VIEWS,
)
from app.web.format import age_text
from app.web.forms import RankQuery
from app.web.wow import cutoff_text, guild_row, guilds_url, rank_url, score_label_of

logger = logging.getLogger(__name__)

UNREADABLE_ANSWER = "The assistant gave an answer this page cannot show."

_kills = TypeAdapter(list[UwfKillRead])


@dataclass(frozen=True)
class Answer:
    """One reply in the chat: a sentence (`text`) or a table (`table` names it)."""

    text: str = ""
    failed: bool = False  # the sentence is an error
    table: str = ""  # "guilds", "rank", "tournament", "results", "champions", "stats"
    understood: str = ""
    url: str = ""  # the page of the site with the same data
    note: str = ""
    context: dict[str, Any] = field(default_factory=dict)


def _shown(asked: int | None, default: int, maximum: int) -> tuple[int, str]:
    """How many rows to show, and a sentence when the user asked for more than we can."""
    if asked is None:
        return default, ""
    if asked > maximum:
        return maximum, f"At most {maximum} can be shown here."
    return asked, ""


def _guilds(args: Mapping[str, Any], data: Any) -> Answer:
    progress = RaidProgressRead.model_validate(data)
    names = tuple(args.get("guilds") or ())
    cutting_edge = bool(args.get("cutting_edge"))
    max_world_rank: int | None = args.get("max_world_rank")
    # "Who has Cutting Edge" asks for all of them, not for the head of a ranking.
    default = RANKING_MAX_LIMIT if cutting_edge or max_world_rank is not None else CHAT_MAX_ROWS
    limit, capped = _shown(args.get("limit"), default, RANKING_MAX_LIMIT)
    found = filter_guilds(
        progress.entries,
        names=names,
        cutting_edge=cutting_edge,
        max_world_rank=max_world_rank,
    )
    filtered = bool(names or cutting_edge or max_world_rank is not None)
    rows = [guild_row(number, entry) for number, entry in found[:limit]]
    chosen = []
    if names:
        chosen.append("guilds: " + ", ".join(names))
    if cutting_edge:
        chosen.append("with Cutting Edge")
    if max_world_rank is not None:
        chosen.append(f"world top {max_world_rank}")
    if args.get("limit") is not None:
        chosen.append(f"top {limit}")
    notes = [capped] if capped else []
    if not rows:
        notes.append(
            "No guild matches. Check the guild names and the filters."
            if filtered
            else "No guild has progress in this raid yet."
        )
    elif filtered:
        notes.append(f"{len(rows)} of {len(found)} matching guilds.")
    elif progress.total > len(rows):
        notes.append(f"The first {len(rows)} of {progress.total} guilds.")
    if filtered and progress.total > len(progress.entries):
        notes.append(f"Only the first {len(progress.entries)} guilds were checked.")
    if progress.updated_at is not None:
        notes.append(f"Updated {age_text(progress.updated_at, datetime.now(UTC))}.")
    return Answer(
        table="guilds" if rows else "",
        understood="; ".join([f"Guild raid progress: {progress.raid.name}", *chosen]),
        url=guilds_url(progress.raid.slug),
        note=" ".join(notes),
        context={"rows": rows},
    )


def _rank(args: Mapping[str, Any], data: Any) -> Answer:
    result = RankingRead.model_validate(data)
    filters = parse_rank_filter(
        args.get("class_names") or (), args.get("specs") or (), args.get("roles") or ()
    )
    names = tuple(args.get("guilds") or ())
    guildless = bool(args.get("guildless"))
    character_names = tuple(args.get("character_names") or ())
    realms = [display_realm_name(slug) for slug in args.get("realms") or ()]
    best_per_class = bool(args.get("best_per_class"))
    limit, capped = _shown(args.get("limit"), CHAT_MAX_ROWS, RANKING_MAX_LIMIT)
    query = RankQuery(
        page=1,
        filters=filters,
        guilds_text=",".join([*names, *([NO_GUILD_WORD] if guildless else [])]),
        guild_names=names,
        guildless=guildless,
        errors=(),
    )
    chosen = []
    if filters.class_names:
        chosen.append("classes: " + ", ".join(filters.class_names))
    if filters.specs:
        chosen.append("specs: " + ", ".join(f"{spec} {owner}" for owner, spec in filters.specs))
    if filters.roles:
        chosen.append("roles: " + ", ".join(role.value for role in filters.roles))
    if names or guildless:
        chosen.append("guilds: " + ", ".join([*names, *(["no guild"] if guildless else [])]))
    if realms:
        chosen.append("realms: " + ", ".join(realms))
    if character_names:
        chosen.append("character: " + " / ".join(character_names))
    if best_per_class:
        chosen.append("the best of every class")
    if args.get("limit") is not None:
        chosen.append(f"top {limit}")
    best_only = bool(args.get("best_only"))
    if best_only:
        chosen.append("the highest score only")
    entries = result.leaders() if best_only else result.entries[:limit]
    if not entries and character_names:
        note = "No character with this or a similar name is in the ranking."
    elif filters.class_names and not filters.score_columns():
        note = "No spec of these classes has this role."
    elif not entries and realms:
        note = "Nothing found. Check the realm name and the other filters."
    elif not entries:
        note = "Nothing found. Check the guild names and the filters."
    else:
        counted = f"{len(entries)} of"
        if best_only:
            counted = "The highest score of"
        note = f"{counted} {result.total} characters, {result.season}."
        for marker_note, cutoffs in (
            ("top 0.1%", result.cutoffs),
            ("top 1%", result.silver_cutoffs),
        ):
            if cutoffs:
                note += f" Cutoff of the {marker_note}: {cutoff_text(cutoffs)}."
    if capped:
        note = f"{capped} {note}"
    if character_names and entries:
        # Everyone who was compared, not only the winner.
        searched = result.entries if best_only else entries
        shown = [entry.name for entry in searched]
        notes = name_notes(character_names, shown, complete=result.total <= len(searched))
        note = " ".join([*(f"{line}." for line in notes), note])
    return Answer(
        table="rank" if entries else "",
        understood="Mythic+ ranking, " + ("; ".join(chosen) or "all characters"),
        # The /wow/rank page cannot search by name or realm: it would show another list.
        url="" if character_names or realms or best_per_class else rank_url(query, 1),
        note=note,
        context={
            "entries": entries,
            "score_label": score_label_of(filters),
            "first_number": None if character_names else 1,
        },
    )


def _cutoffs(args: Mapping[str, Any], data: Any) -> Answer:
    result = RankingRead.model_validate(data)
    lines = [
        f"Top {share}: {cutoff_text(cutoffs)}."
        for share, cutoffs in (("0.1%", result.cutoffs), ("1%", result.silver_cutoffs))
        if cutoffs
    ]
    return Answer(
        understood=f"Mythic+ score cutoffs, {result.season or 'no season yet'}",
        text=" ".join(lines) or "The cutoffs are not known yet.",
    )


def _tournament(args: Mapping[str, Any], data: Any) -> Answer:
    result = TournamentRead.model_validate(data)
    chosen = args.get("tournament_format") or TOURNAMENT_DEFAULT_FORMAT
    limit, capped = _shown(args.get("limit"), TOURNAMENT_DEFAULT_TOP, TOURNAMENT_DEFAULT_TOP)
    categories = [
        category.model_copy(update={"entries": category.entries[:limit]})
        for category in result.categories
        if category.entries
    ]
    top = f", top {limit}" if args.get("limit") is not None else ""
    return Answer(
        table="tournament" if categories else "",
        understood=f"Tournament of {TOURNAMENT_GUILD.name}: {TOURNAMENT_FORMATS[chosen]}{top}",
        url=f"/wow/tournament?{urlencode({'format': chosen})}",
        note=" ".join(filter(None, [capped, result.season])) if categories else "Nothing found.",
        context={"categories": categories, "labels": TOURNAMENT_CATEGORY_LABELS},
    )


def _uwf(args: Mapping[str, Any], data: Any) -> Answer:
    view = args.get("view") or UWF_DEFAULT_VIEW
    expansion: str | None = args.get("expansion")
    season: int | None = args.get("season")
    guild: str | None = args.get("guild")
    kills = uwf.filter_kills(_kills.validate_python(data), expansion=expansion, season=season)
    seasons = uwf.group_seasons(kills)
    parts = [UWF_VIEWS[view].lower()]
    params: dict[str, str | int] = {"view": view}
    if expansion:
        parts.append(expansion)
        params["expansion"] = expansion
    if season is not None:
        parts.append(f"season {season}")
        params["season"] = season
    if guild:
        parts.append(guild)
    context: dict[str, Any]
    note = "" if kills else "Nothing found."
    if view == "results":
        context = {"season_views": uwf.season_views(seasons, one_expansion=expansion is not None)}
    else:
        rows: list[MedalRow] | list[StatsRow]
        rows = medal_table(seasons) if view == "champions" else statistics(seasons)
        if guild:  # after the tables are built: the places are among all guilds
            rows = cast(
                "list[MedalRow] | list[StatsRow]",
                [row for row in rows if row.guild_name.casefold() == guild.casefold()],
            )
            if not rows:
                note = (
                    "This guild is not in the medal table."
                    if view == "champions"
                    else "This guild has no UWF results. Check the name."
                )
        if len(rows) > CHAT_MAX_ROWS:
            note = f"The first {CHAT_MAX_ROWS} of {len(rows)} guilds."
        context = {"rows": rows[:CHAT_MAX_ROWS]}
    has_table = bool(kills) and bool(context.get("rows", True))
    return Answer(
        table=view if has_table else "",
        understood="Ukrainian World First: " + ", ".join(parts),
        url=f"/wow/uwf?{urlencode(params)}",
        note=note,
        context=context,
    )


_BUILDERS: dict[str, Callable[[Mapping[str, Any], Any], Answer]] = {
    TOOL_GUILDS: _guilds,
    TOOL_RANK: _rank,
    TOOL_CUTOFFS: _cutoffs,
    TOOL_TOURNAMENT: _tournament,
    TOOL_UWF: _uwf,
}


def build_answer(response: ChatResponse) -> Answer:
    if response.kind != "tool":
        return Answer(text=response.text or "")
    try:
        return _BUILDERS[response.tool or ""](response.args or {}, response.data)
    except (KeyError, TypeError, ValueError):  # ValueError: also pydantic's ValidationError
        # Without the data: only the tool, the site and the service are out of step.
        logger.warning("Cannot show the answer of the tool %r", response.tool)
        return Answer(text=UNREADABLE_ANSWER, failed=True)
