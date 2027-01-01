"""The pages of the WoW module. Every page is plain HTML that works without JavaScript; htmx only
swaps the part of the page that changed (the server always answers with the whole page)."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from math import ceil
from typing import Annotated, cast
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.clients.api import ApiError
from app.modules.wow.constants import FOREVER_RULESET_LABELS
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.guild_filters import is_cleared
from app.modules.wow.guild_options import GuildOption, guild_options, progress_text
from app.modules.wow.raider_io_links import forever_guild_url, guild_url
from app.modules.wow.rank_filters import SPEC_SEPARATOR, RankFilter
from app.modules.wow.schemas import RaidProgressEntryRead, RankingRead
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS
from app.modules.wow.uwf_views import medal_table, statistics
from app.web import uwf
from app.web.cache import CachedApi
from app.web.config import WebSettings
from app.web.constants import (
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
    VERSION_COOKIE,
    VERSION_COOKIE_MAX_AGE,
    VERSION_LABELS,
)
from app.web.format import age_text
from app.web.forms import (
    RankQuery,
    available_roles,
    parse_guild_page,
    parse_guild_search,
    parse_guild_version,
    parse_rank_query,
    parse_tier,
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


def guild_row(number: int, entry: RaidProgressEntryRead) -> GuildRow:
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
        cleared=is_cleared(entry),
    )


def guilds_url(
    raid: str = "",
    *,
    version: GameVersion = DEFAULT_VERSION,
    search: str = "",
    page: int = 1,
    show_all: bool = False,
    tier: int | None = None,
) -> str:
    """The address of /wow/guilds with only the parameters that differ from the defaults.

    A raid means retail, so a retail address with a raid does not name the version.
    """
    params: dict[str, str] = {}
    if version is not DEFAULT_VERSION:
        params["version"] = version.value
    if raid:
        params["raid"] = raid
    if tier is not None:
        params["tier"] = str(tier)
    if search:
        params["q"] = search
    if show_all:
        params["all"] = "1"
    elif page > 1:
        params["page"] = str(page)
    return f"/wow/guilds?{urlencode(params)}"


def _paginate[Row](
    rows: list[Row], params: Mapping[str, str], url: Callable[..., str]
) -> dict[str, object]:
    """What the guild table and its pager need: the visible rows and the page links."""
    page, show_all = parse_guild_page(params)
    pages = max(ceil(len(rows) / GUILDS_PAGE_SIZE), 1)
    if show_all:
        page, visible = 1, rows
    else:
        page = min(page, pages)  # a page beyond the end is the last page
        start = (page - 1) * GUILDS_PAGE_SIZE
        visible = rows[start : start + GUILDS_PAGE_SIZE]
    return {
        "rows": visible,
        "count": len(rows),  # after the search
        "poll_seconds": GUILDS_POLL_SECONDS,
        "poll_url": url(page=page, show_all=show_all),
        "page": page,
        "pages": pages,
        "show_all": show_all,
        "first_url": url(page=1) if page > 1 else None,
        "prev_url": url(page=page - 1) if page > 1 else None,
        "next_url": url(page=page + 1) if page < pages else None,
        "last_url": url(page=pages) if page < pages else None,
        "all_url": url(show_all=True) if pages > 1 and not show_all else None,
        "paged_url": url(page=1) if show_all and pages > 1 else None,
    }


def _updated(updated_at: datetime | None) -> str | None:
    return None if updated_at is None else age_text(updated_at, datetime.now(UTC))


def _version_links(current: GameVersion) -> list[tuple[str, bool, str]]:
    return [
        (label, value == current.value, f"{router.prefix}/guilds/version/{value}")
        for value, label in VERSION_LABELS
    ]


@router.get("")
async def wow_home() -> RedirectResponse:
    """The WoW section has no page of its own yet (307: browsers must not remember it)."""
    return RedirectResponse(f"{router.prefix}/guilds")


@router.get("/guilds/version/{version}")
async def choose_version(request: Request, version: GameVersion) -> RedirectResponse:
    """Remember the choice of the switch. Only this address writes the cookie, so the polling
    of a tab that still shows the other version cannot change it."""
    settings: WebSettings = request.app.state.settings
    response = RedirectResponse(
        f"{router.prefix}/guilds?version={version.value}", status_code=status.HTTP_303_SEE_OTHER
    )
    # Lax, not Strict: the choice must also work after a link from another site.
    response.set_cookie(
        VERSION_COOKIE,
        version.value,
        max_age=VERSION_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=bool(settings.site_host),
    )
    return response


@router.get("/guilds", response_class=HTMLResponse)
async def guilds_page(request: Request, api: Api) -> HTMLResponse:
    params = request.query_params
    if parse_guild_version(params, request.cookies) is GameVersion.FOREVER:
        return await _forever_guilds(request, api)
    raids = await api.raids()
    slug = (params.get("raid") or "").strip() or None
    if slug is not None and slug not in {raid.slug for raid in raids}:
        raise HTTPException(status_code=404, detail="Unknown raid.")
    progress = await api.raid_progress(raid=slug, limit=GUILDS_LIMIT)
    search = parse_guild_search(params)
    needle = search.casefold()
    rows = [
        guild_row(number, entry)
        for number, entry in enumerate(progress.entries, start=1)
        if needle in entry.guild_name.casefold()
    ]
    current = progress.raid.slug
    return render(
        request,
        "wow/guilds.html",
        {
            **_paginate(rows, params, partial(guilds_url, current, search=search)),
            "versions": _version_links(GameVersion.RETAIL),
            # The newest raid first; the tabs keep the search but start from the first page.
            "tabs": [
                (item.name, item.slug == current, guilds_url(item.slug, search=search))
                for item in reversed(raids)
            ],
            "raid": progress.raid,
            "search": search,
            "total": progress.total,
            "shown_count": len(progress.entries),
            "updated": _updated(progress.updated_at),
        },
    )


@dataclass(frozen=True)
class ForeverGuildRow:
    number: int  # the place in the whole ranking, also while the list is filtered
    name: str
    url: str
    ruleset: str
    region: str
    kills: list[tuple[int, int]]  # (killed, bosses) per raid
    pulls: int | None
    pulls_incomplete: bool
    cleared: bool


async def _forever_guilds(request: Request, api: CachedApi) -> HTMLResponse:
    params = request.query_params
    tier = parse_tier(params)  # None: the API picks the tier, and the address stays without it
    progress = await api.forever_progress(limit=GUILDS_LIMIT, tier=tier)
    search = parse_guild_search(params)
    needle = search.casefold()
    rows = [
        ForeverGuildRow(
            number=entry.place,
            name=entry.guild,
            url=forever_guild_url(entry.region, entry.ruleset, entry.guild),
            ruleset=FOREVER_RULESET_LABELS.get(entry.ruleset, entry.ruleset),
            region=entry.region.upper(),
            kills=[
                (killed, raid.bosses)
                for killed, raid in zip(entry.kills, progress.raids, strict=True)
            ],
            pulls=entry.pulls or None,
            pulls_incomplete=entry.pulls_incomplete,
            cleared=entry.cleared,
        )
        for entry in progress.items
        if needle in entry.guild.casefold()
    ]
    url = partial(guilds_url, version=GameVersion.FOREVER, search=search, tier=tier)
    pagination = _paginate(rows, params, url)
    return render(
        request,
        "wow/forever_guilds.html",
        {
            **pagination,
            "versions": _version_links(GameVersion.FOREVER),
            "raids": progress.raids,
            # The newest tier first; the tabs keep the search but start from the first page.
            "tabs": [
                (
                    f"Tier {number}",
                    number == progress.tier,
                    guilds_url(version=GameVersion.FOREVER, search=search, tier=number),
                )
                for number in reversed(progress.tiers)
            ],
            "tier": tier,
            "search": search,
            "total": progress.total,
            "shown_count": len(progress.items),
            "updated": _updated(progress.updated_at),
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
    if query.guilds_text:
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


def score_label_of(filters: RankFilter) -> str:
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


def cutoff_text(cutoffs: Mapping[str, float]) -> str:
    """For example "EU 3450, US 3400"; empty without cutoffs."""
    return ", ".join(f"{region.upper()} {score:g}" for region, score in sorted(cutoffs.items()))


async def _guild_choices(api: CachedApi) -> list[GuildOption]:
    """The guilds offered under the guild field, best progress in the current raid first."""
    guilds = await api.guilds(game_version=DEFAULT_VERSION.value, limit=GUILDS_LIMIT)
    ranking = await api.raid_progress(raid=None, limit=GUILDS_LIMIT)  # None: the current raid
    return guild_options(guilds, ranking.entries)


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
        cutoffs = cutoff_text(result.cutoffs)
        silver_cutoffs = cutoff_text(result.silver_cutoffs)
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
            "score_label": score_label_of(query.filters),
            "class_names": CLASS_NAMES,
            # Every spec is in the form; only those of the chosen classes are shown (rank.js).
            "class_specs": CLASS_SPECS,
            "separator": SPEC_SEPARATOR,
            "role_labels": RANK_ROLE_LABELS,
            "offered_roles": available_roles(query.filters),
            "guild_options": await _guild_choices(api),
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
