"""The pages of the WoW module. Every page is plain HTML that works without JavaScript; htmx only
swaps the part of the page that changed (the server always answers with the whole page)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.clients.api import ApiError
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.raids import LETTER_OF_DIFFICULTY, RaidDifficulty
from app.modules.wow.schemas import RaidProgressEntryRead
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS
from app.web import uwf
from app.web.cache import CachedApi
from app.web.constants import (
    GUILDS_LIMIT,
    GUILDS_POLL_SECONDS,
    RANK_MAX_TOP,
    RANK_ROLES,
    TOURNAMENT_CATEGORY_LABELS,
    TOURNAMENT_FORMATS,
    TOURNAMENT_GUILD,
    TOURNAMENT_MAX_TOP_SHOWN,
    UWF_VIEWS,
)
from app.web.format import age_text
from app.web.forms import (
    parse_guild_search,
    parse_rank_query,
    parse_tournament_query,
    parse_uwf_query,
)
from app.web.templating import render

router = APIRouter(prefix="/wow")

# What the API says with these statuses is a sentence for the visitor ("422: unknown season").
_EXPLAINED_STATUSES = (404, 422)


def get_api(request: Request) -> CachedApi:
    return cast(CachedApi, request.app.state.api)


Api = Annotated[CachedApi, Depends(get_api)]


def _explained(error: ApiError) -> str | None:
    """The sentence of the API for the visitor, or None when the error is ours to report."""
    if error.status_code in _EXPLAINED_STATUSES and error.detail:
        return error.detail
    return None


# ---- /wow/guilds ------------------------------------------------------------------------------


@dataclass(frozen=True)
class GuildRow:
    number: int  # the place in the whole ranking, also while the list is filtered
    name: str
    realm_name: str
    region: str
    progress: str  # "8/9 M"
    world_rank: int | None
    pulls: int | None
    best_percent: str | None  # "12.5%"
    cleared: bool  # a mythic full clear


def _guild_row(number: int, entry: RaidProgressEntryRead) -> GuildRow:
    letter = LETTER_OF_DIFFICULTY[RaidDifficulty(entry.difficulty)]
    return GuildRow(
        number=number,
        name=entry.guild_name,
        realm_name=entry.realm_name,
        region=entry.region.upper(),
        progress=f"{entry.bosses_killed}/{entry.bosses_total} {letter}",
        world_rank=entry.world_rank or None,
        pulls=entry.pulls or None,
        best_percent=None if entry.best_percent is None else f"{entry.best_percent:g}%",
        cleared=entry.difficulty == RaidDifficulty.MYTHIC
        and entry.bosses_killed == entry.bosses_total,
    )


@router.get("/guilds", response_class=HTMLResponse)
async def guilds_page(request: Request, api: Api) -> HTMLResponse:
    params = request.query_params
    raids = await api.raids()
    slug = (params.get("raid") or "").strip() or None
    if slug is not None and slug not in {raid.slug for raid in raids}:
        raise HTTPException(status_code=404, detail="Unknown raid.")
    progress = await api.raid_progress(raid=slug, limit=GUILDS_LIMIT)
    search = parse_guild_search(params)
    needle = search.casefold()
    rows = [
        _guild_row(number, entry)
        for number, entry in enumerate(progress.entries, start=1)
        if needle in entry.guild_name.casefold()
    ]
    updated = None
    if progress.updated_at is not None:
        updated = age_text(progress.updated_at, datetime.now(UTC))
    return render(
        request,
        "wow/guilds.html",
        {
            "raids": list(reversed(raids)),  # the newest raid first
            "raid": progress.raid,
            "rows": rows,
            "search": search,
            "total": progress.total,
            "shown_count": len(progress.entries),
            "updated": updated,
            "poll_seconds": GUILDS_POLL_SECONDS,
        },
    )


# ---- /wow/rank --------------------------------------------------------------------------------


@router.get("/rank", response_class=HTMLResponse)
async def rank_page(request: Request, api: Api) -> HTMLResponse:
    query = parse_rank_query(request.query_params)
    errors = list(query.errors)
    result = None
    if not errors:
        try:
            result = await api.ranking(
                guilds=query.guild_names,
                guildless=query.guildless,
                class_name=query.class_name,
                spec=query.spec,
                role=query.role,
                min_score=query.min_score,
                limit=query.top,
            )
        except ApiError as error:
            sentence = _explained(error)
            if sentence is None:
                raise
            errors.append(sentence)
    cutoffs = ""
    if result is not None:
        cutoffs = ", ".join(f"{r.upper()} {s:g}" for r, s in sorted(result.cutoffs.items()))
    return render(
        request,
        "wow/rank.html",
        {
            "query": query,
            "errors": errors,
            "result": result,
            "cutoffs": cutoffs,
            "score_label": query.spec or query.role,
            "class_names": CLASS_NAMES,
            "spec_names": sorted({s.name for specs in CLASS_SPECS.values() for s in specs}),
            "roles": RANK_ROLES,
            "max_top": RANK_MAX_TOP,
        },
    )


# ---- /wow/tournament --------------------------------------------------------------------------


@router.get("/tournament", response_class=HTMLResponse)
async def tournament_page(request: Request, api: Api) -> HTMLResponse:
    tournament_format, top = parse_tournament_query(request.query_params)
    guild = TOURNAMENT_GUILD
    result = None
    message = None
    try:
        result = await api.tournament(
            region=guild.region,
            realm=guild.realm,
            guild=guild.name,
            tournament_format=tournament_format,
            top=top,
        )
    except ApiError as error:
        message = _explained(error)
        if message is None:
            raise
    categories = [] if result is None else [c for c in result.categories if c.entries]
    return render(
        request,
        "wow/tournament.html",
        {
            "result": result,
            "message": message,
            "categories": categories,
            "labels": TOURNAMENT_CATEGORY_LABELS,
            "formats": TOURNAMENT_FORMATS,
            "format": tournament_format,
            "top": top,
            "guild_name": guild.name,
            "max_top": TOURNAMENT_MAX_TOP_SHOWN,
        },
    )


# ---- /wow/uwf ---------------------------------------------------------------------------------


@router.get("/uwf", response_class=HTMLResponse)
async def uwf_page(request: Request, api: Api) -> HTMLResponse:
    view, expansion, season = parse_uwf_query(request.query_params)
    everything = await api.uwf_kills(game_version=DEFAULT_VERSION.value)
    expansions = list(dict.fromkeys(kill.expansion for kill in everything))  # chronological
    kills = uwf.filter_kills(everything, expansion=expansion, season=season)
    seasons = uwf.group_seasons(kills)
    return render(
        request,
        "wow/uwf.html",
        {
            "views": UWF_VIEWS,
            "view": view,
            "expansion": expansion,
            "season": season,
            "expansions": list(reversed(expansions)),  # the newest first
            "season_views": uwf.season_views(seasons, one_expansion=expansion is not None)
            if view == "results"
            else [],
            "champions": uwf.champions(seasons) if view == "champions" else [],
            "stats": uwf.statistics(seasons) if view == "stats" else [],
            "empty": not kills,
        },
    )
