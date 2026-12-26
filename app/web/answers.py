"""An answer of the assistant -> what the chat page renders.

The model picks a tool and its arguments, we render the data. The line `understood` says what was
asked for, so that a wrong pick is visible.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

from pydantic import TypeAdapter

from app.modules.wow.rank_filters import parse_rank_filter
from app.modules.wow.schemas import RaidProgressRead, RankingRead, TournamentRead, UwfKillRead
from app.modules.wow.uwf_views import medal_table, statistics
from app.orchestrator.constants import TOOL_GUILDS, TOOL_RANK, TOOL_TOURNAMENT, TOOL_UWF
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


def _guilds(args: Mapping[str, Any], data: Any) -> Answer:
    progress = RaidProgressRead.model_validate(data)
    rows = [
        guild_row(number, entry)
        for number, entry in enumerate(progress.entries[:CHAT_MAX_ROWS], start=1)
    ]
    notes = []
    if not rows:
        notes.append("No guild has progress in this raid yet.")
    elif progress.total > len(rows):
        notes.append(f"The first {len(rows)} of {progress.total} guilds.")
    if progress.updated_at is not None:
        notes.append(f"Updated {age_text(progress.updated_at, datetime.now(UTC))}.")
    return Answer(
        table="guilds" if rows else "",
        understood=f"Guild raid progress: {progress.raid.name}",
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
    entries = result.entries[:CHAT_MAX_ROWS]
    if not entries:
        note = "Nothing found. Check the guild names and the filters."
    else:
        note = f"{len(entries)} of {result.total} characters, {result.season}."
        for marker_note, cutoffs in (
            ("top 0.1%", result.cutoffs),
            ("top 1%", result.silver_cutoffs),
        ):
            if cutoffs:
                note += f" Cutoff of the {marker_note}: {cutoff_text(cutoffs)}."
    return Answer(
        table="rank" if entries else "",
        understood="Mythic+ ranking, " + ("; ".join(chosen) or "all characters"),
        url=rank_url(query, 1),
        note=note,
        context={"entries": entries, "score_label": score_label_of(filters)},
    )


def _tournament(args: Mapping[str, Any], data: Any) -> Answer:
    result = TournamentRead.model_validate(data)
    chosen = args.get("tournament_format") or TOURNAMENT_DEFAULT_FORMAT
    categories = [category for category in result.categories if category.entries]
    return Answer(
        table="tournament" if categories else "",
        understood=f"Tournament of {TOURNAMENT_GUILD.name}: {TOURNAMENT_FORMATS[chosen]}",
        url=f"/wow/tournament?{urlencode({'format': chosen})}",
        note=(result.season or "") if categories else "Nothing found.",
        context={"categories": categories, "labels": TOURNAMENT_CATEGORY_LABELS},
    )


def _uwf(args: Mapping[str, Any], data: Any) -> Answer:
    view = args.get("view") or UWF_DEFAULT_VIEW
    expansion: str | None = args.get("expansion")
    season: int | None = args.get("season")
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
    context: dict[str, Any]
    note = "" if kills else "Nothing found."
    if view == "results":
        context = {"season_views": uwf.season_views(seasons, one_expansion=expansion is not None)}
    else:
        rows = medal_table(seasons) if view == "champions" else statistics(seasons)
        if len(rows) > CHAT_MAX_ROWS:
            note = f"The first {CHAT_MAX_ROWS} of {len(rows)} guilds."
        context = {"rows": rows[:CHAT_MAX_ROWS]}
    return Answer(
        table=view if kills else "",
        understood="Ukrainian World First: " + ", ".join(parts),
        url=f"/wow/uwf?{urlencode(params)}",
        note=note,
        context=context,
    )


_BUILDERS: dict[str, Callable[[Mapping[str, Any], Any], Answer]] = {
    TOOL_GUILDS: _guilds,
    TOOL_RANK: _rank,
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
