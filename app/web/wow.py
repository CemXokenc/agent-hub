"""The pages of the WoW module. Every page is plain HTML that works without JavaScript; htmx only
swaps the part of the page that changed (the server always answers with the whole page)."""

from dataclasses import dataclass
from datetime import UTC, datetime
from math import ceil
from typing import Annotated, cast
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.clients.api import ApiError
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.guild_options import GuildOption, guild_options, progress_text
from app.modules.wow.raider_io_links import guild_url
from app.modules.wow.raids import RaidDifficulty
from app.modules.wow.rank_filters import SPEC_SEPARATOR, RankFilter
from app.modules.wow.schemas import RaidProgressEntryRead, RankingRead
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS
from app.modules.wow.uwf_views import medal_table, statistics
from app.web import uwf
from app.web.cache import CachedApi
from app.web.constants import (
    ALL_GUILDS_WORD,
    GUILDS_LIMIT,
    GUILDS_PAGE_SIZE,
    GUILDS_POLL_SECONDS,
    NO_GUILD_WORD,
    RANK_MAX_GUILDS,
    RANK_PAGE_SIZE,
    RANK_ROLE_LABELS,
    TOURNAMENT_CATEGORY_LABELS,
    TOURNAMENT_FORMATS,
    TOURNAMENT_GUILD,
    UWF_VIEWS,
)
from app.web.format import age_text
from app.web.forms import (
    RankQuery,
    available_roles,
    parse_guild_page,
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
    url: str  # the raider.io page of the guild
    realm_name: str
    region: str
    progress: str  # "8/9 M"
    world_rank: int | None
    pulls: int | None
    best_percent: str | None  # "12.5%"
    cleared: bool  # a mythic full clear


def _guild_row(number: int, entry: RaidProgressEntryRead) -> GuildRow:
    return GuildRow(
        number=number,
        name=entry.guild_name,
        url=guild_url(entry.region, entry.realm_slug, entry.guild_name),
        realm_name=entry.realm_name,
        region=entry.region.upper(),
        progress=progress_text(entry),
        world_rank=entry.world_rank or None,
        pulls=entry.pulls or None,
        best_percent=None if entry.best_percent is None else f"{entry.best_percent:g}%",
        cleared=entry.difficulty == RaidDifficulty.MYTHIC
        and entry.bosses_killed == entry.bosses_total,
    )


def guilds_url(raid: str, *, search: str = "", page: int = 1, show_all: bool = False) -> str:
    """The address of /wow/guilds with only the parameters that differ from the defaults."""
    params = {"raid": raid}
    if search:
        params["q"] = search
    if show_all:
        params["all"] = "1"
    elif page > 1:
        params["page"] = str(page)
    return f"/wow/guilds?{urlencode(params)}"


@router.get("")
async def wow_home() -> RedirectResponse:
    """The WoW section has no page of its own yet (307: browsers must not remember it)."""
    return RedirectResponse(f"{router.prefix}/guilds")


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
    page, show_all = parse_guild_page(params)
    pages = max(ceil(len(rows) / GUILDS_PAGE_SIZE), 1)
    if show_all:
        page, visible = 1, rows
    else:
        page = min(page, pages)  # a page beyond the end is the last page
        start = (page - 1) * GUILDS_PAGE_SIZE
        visible = rows[start : start + GUILDS_PAGE_SIZE]
    current = progress.raid.slug

    def url(page_number: int, all_pages: bool = False) -> str:
        return guilds_url(current, search=search, page=page_number, show_all=all_pages)

    updated = None
    if progress.updated_at is not None:
        updated = age_text(progress.updated_at, datetime.now(UTC))
    return render(
        request,
        "wow/guilds.html",
        {
            # The newest raid first; the tabs keep the search but start from the first page.
            "tabs": [
                (item.name, item.slug == current, guilds_url(item.slug, search=search))
                for item in reversed(raids)
            ],
            "raid": progress.raid,
            "rows": visible,
            "search": search,
            "count": len(rows),  # after the search
            "total": progress.total,
            "shown_count": len(progress.entries),
            "updated": updated,
            "poll_seconds": GUILDS_POLL_SECONDS,
            "poll_url": url(page, show_all),
            "page": page,
            "pages": pages,
            "show_all": show_all,
            "prev_url": url(page - 1) if page > 1 else None,
            "next_url": url(page + 1) if page < pages else None,
            "all_url": url(1, True) if pages > 1 and not show_all else None,
            "paged_url": url(1) if show_all and pages > 1 else None,
        },
    )


# ---- /wow/rank --------------------------------------------------------------------------------


def rank_url(query: RankQuery, page: int) -> str:
    """The address of /wow/rank with only the parameters that differ from the defaults."""
    filters = query.filters
    params: dict[str, str | list[str]] = {}
    if filters.class_names:
        params["class"] = list(filters.class_names)
    if filters.specs:
        params["spec"] = [SPEC_SEPARATOR.join(spec) for spec in filters.specs]
    if filters.roles:
        params["role"] = [role.value for role in filters.roles]
    if query.guilds_text != ALL_GUILDS_WORD:
        params["guilds"] = query.guilds_text
    if page > 1:
        params["page"] = str(page)
    return f"/wow/rank?{urlencode(params, doseq=True)}" if params else "/wow/rank"


async def _ranking_page(api: CachedApi, query: RankQuery) -> tuple[RankingRead, int, int]:
    """(the rows, the page shown, the number of pages). A page beyond the end is the last one."""

    async def fetch(page: int) -> RankingRead:
        return await api.ranking(
            guilds=query.guild_names,
            guildless=query.guildless,
            class_names=query.filters.class_names,
            specs=[SPEC_SEPARATOR.join(spec) for spec in query.filters.specs],
            roles=[role.value for role in query.filters.roles],
            limit=RANK_PAGE_SIZE,
            offset=(page - 1) * RANK_PAGE_SIZE,
        )

    page = query.page
    result = await fetch(page)
    pages = max(ceil(result.total / RANK_PAGE_SIZE), 1)
    if page > pages:
        page = pages
        result = await fetch(page)
    return result, page, pages


def _score_label(filters: RankFilter) -> str:
    """What the score column of the table holds."""
    columns = {name for names in filters.score_columns().values() for name in names}
    if columns <= {"score_all"}:
        return "all"
    if len(columns) == 1:
        if len(filters.specs) == 1 and len(filters.class_names) == 1:
            return filters.specs[0][1]
        if not filters.specs and len(filters.roles) == 1:
            return filters.roles[0].value
    return "best of selected"


async def _guild_choices(api: CachedApi, query: RankQuery) -> list[GuildOption]:
    """The guild list of the form. A chosen name that is not in it (an old or mistyped link) is
    put first, so that its box stays checked and can be unchecked."""
    guilds = await api.guilds(game_version=DEFAULT_VERSION.value, limit=GUILDS_LIMIT)
    ranking = await api.raid_progress(raid=None, limit=GUILDS_LIMIT)  # None: the current raid
    options = guild_options(guilds, ranking.entries)
    known = {option.name.lower() for option in options}
    unknown = [
        GuildOption(name=name, realms=(), progress=None)
        for name in query.guild_names
        if name.lower() not in known
    ]
    return unknown + options


@router.get("/rank", response_class=HTMLResponse)
async def rank_page(request: Request, api: Api) -> HTMLResponse:
    query = parse_rank_query(request.query_params)
    errors = list(query.errors)
    result = None
    page = pages = 1
    if not errors:
        try:
            result, page, pages = await _ranking_page(api, query)
        except ApiError as error:
            sentence = _explained(error)
            if sentence is None:
                raise
            errors.append(sentence)
    cutoffs = silver_cutoffs = ""
    if result is not None:
        cutoffs = ", ".join(f"{r.upper()} {s:g}" for r, s in sorted(result.cutoffs.items()))
        silver_cutoffs = ", ".join(
            f"{r.upper()} {s:g}" for r, s in sorted(result.silver_cutoffs.items())
        )
    return render(
        request,
        "wow/rank.html",
        {
            "query": query,
            "errors": errors,
            "result": result,
            "page": page,
            "pages": pages,
            "first_number": (page - 1) * RANK_PAGE_SIZE + 1,  # the place of the first row
            "first_url": rank_url(query, 1) if page > 1 else None,
            "prev_url": rank_url(query, page - 1) if page > 1 else None,
            "next_url": rank_url(query, page + 1) if page < pages else None,
            "last_url": rank_url(query, pages) if page < pages else None,
            "cutoffs": cutoffs,
            "silver_cutoffs": silver_cutoffs,
            "score_label": _score_label(query.filters),
            "class_names": CLASS_NAMES,
            # Every spec is in the form; only those of the chosen classes are shown (rank.js).
            "class_specs": CLASS_SPECS,
            "separator": SPEC_SEPARATOR,
            "role_labels": RANK_ROLE_LABELS,
            "offered_roles": available_roles(query.filters),
            "guild_options": await _guild_choices(api, query),
            "chosen_guilds": {name.lower() for name in query.guild_names},
            "guildless": query.guildless,
            "no_guild_word": NO_GUILD_WORD,
            "max_guilds": RANK_MAX_GUILDS,
        },
    )


# ---- /wow/tournament --------------------------------------------------------------------------


@router.get("/tournament", response_class=HTMLResponse)
async def tournament_page(request: Request, api: Api) -> HTMLResponse:
    tournament_format = parse_tournament_query(request.query_params)
    guild = TOURNAMENT_GUILD
    result = None
    message = None
    try:
        result = await api.tournament(
            region=guild.region,
            realm=guild.realm,
            guild=guild.name,
            tournament_format=tournament_format,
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
            "guild_name": guild.name,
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
            "medals": medal_table(seasons) if view == "champions" else [],
            "stats": statistics(seasons) if view == "stats" else [],
            "empty": not kills,
        },
    )
