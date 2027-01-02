"""HTTP endpoints of the WoW module.

The router is thin: parse the request, call the service, return the response.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.core.database import DbSession
from app.integrations.dependencies import RaiderIoClient
from app.integrations.raider_io import (
    CharacterNotFoundError,
    CharacterPrivateError,
    GuildNotFoundError,
    RaiderIoError,
)
from app.modules.auth.dependencies import CurrentUser
from app.modules.wow import forever, raid_progress, ranking, service, uwf
from app.modules.wow.constants import (
    API_MAX_LIMIT,
    DEFAULT_PAGE_SIZE,
    FOREVER_FIRST_TIER,
    FOREVER_PROGRESS_DEFAULT_LIMIT,
    GUILD_NOT_FOUND_DETAIL,
    RAID_PROGRESS_DEFAULT_LIMIT,
    RANKING_DEFAULT_LIMIT,
    RANKING_MAX_FILTER_VALUES,
    RANKING_MAX_LIMIT,
    RANKING_MAX_NAMES,
    RANKING_MAX_OFFSET,
    SYNC_RUNS_DEFAULT_LIMIT,
    TOURNAMENT_DEFAULT_TOP,
    TOURNAMENT_MAX_TOP,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, UnsupportedGameVersionError
from app.modules.wow.raids import CURRENT_RAID, RAIDS, find_raid
from app.modules.wow.regions import UnsupportedRegionError, parse_region
from app.modules.wow.schemas import (
    CharacterAdd,
    CharacterAddResult,
    CharacterRead,
    ForeverProgressEntryRead,
    ForeverProgressRead,
    ForeverRaidRead,
    GuildAdd,
    GuildAddResult,
    GuildRead,
    RaidProgressEntryRead,
    RaidProgressRead,
    RaidRead,
    RankingRead,
    SyncRunRead,
    TournamentRead,
    UwfKillCreate,
    UwfKillRead,
)
from app.modules.wow.specs import UnknownClassError, UnknownSpecError
from app.modules.wow.sync import add_character, sync_guild
from app.modules.wow.utils import normalize_realm_slug

# Pagination parameters, declared once and reused by every list endpoint.
# Without a limit, thousands of rows would produce a huge response.
Limit = Annotated[int, Query(ge=1, le=API_MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0)]

guilds_router = APIRouter(prefix="/guilds", tags=["wow: guilds"])
characters_router = APIRouter(prefix="/characters", tags=["wow: characters"])
sync_runs_router = APIRouter(prefix="/sync-runs", tags=["wow: sync"])
uwf_router = APIRouter(prefix="/uwf", tags=["wow: uwf"])
tournament_router = APIRouter(prefix="/tournament", tags=["wow: tournament"])
raids_router = APIRouter(prefix="/raids", tags=["wow: raids"])
forever_router = APIRouter(prefix="/forever", tags=["wow: forever"])


def _http_error(error: Exception) -> HTTPException:
    """Translate domain errors into HTTP answers."""
    if isinstance(error, GuildNotFoundError | CharacterNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    # 422, not 403: 403 would look like a refusal of OUR API key.
    if isinstance(error, UnsupportedGameVersionError | CharacterPrivateError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error))
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)
    )  # raider.io itself failed


@guilds_router.post("", response_model=GuildAddResult)
async def add_guild(
    body: GuildAdd, db: DbSession, client: RaiderIoClient, _: CurrentUser
) -> GuildAddResult:
    """Fetch a guild with its members and start tracking it. Safe to repeat."""
    try:
        result = await sync_guild(db, client, **body.model_dump(), track=True)
    except (RaiderIoError, UnsupportedGameVersionError) as error:
        raise _http_error(error) from error
    await db.commit()
    await db.refresh(result.guild)  # load values set by the database (updated_at)
    return GuildAddResult(
        guild=GuildRead.model_validate(result.guild), characters_saved=result.characters_saved
    )


@guilds_router.get("", response_model=list[GuildRead])
async def list_guilds(
    db: DbSession,
    game_version: str | None = None,  # optional filter: ?game_version=retail
    tracked: bool | None = None,  # optional filter: ?tracked=true
    limit: Limit = DEFAULT_PAGE_SIZE,
    offset: Offset = 0,
) -> list[GuildRead]:
    guilds = await service.list_guilds(
        db, game_version=game_version, tracked=tracked, limit=limit, offset=offset
    )
    return [GuildRead.model_validate(guild) for guild in guilds]


@guilds_router.get("/{guild_id}", response_model=GuildRead)
async def get_guild(guild_id: int, db: DbSession) -> GuildRead:
    guild = await service.get_guild(db, guild_id)
    if guild is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GUILD_NOT_FOUND_DETAIL)
    return GuildRead.model_validate(guild)


@guilds_router.get("/{guild_id}/characters", response_model=list[CharacterRead])
async def list_guild_characters(
    guild_id: int, db: DbSession, limit: Limit = DEFAULT_PAGE_SIZE, offset: Offset = 0
) -> list[CharacterRead]:
    # Distinguish "guild does not exist" (404) from "guild exists but has no characters" ([]).
    if await service.get_guild(db, guild_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GUILD_NOT_FOUND_DETAIL)
    characters = await service.list_characters(db, guild_id=guild_id, limit=limit, offset=offset)
    return [CharacterRead.model_validate(character) for character in characters]


@characters_router.post(
    "",
    response_model=CharacterAddResult,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_200_OK: {"description": "The character was already known and is refreshed"}
    },
)
async def add_one_character(
    body: CharacterAdd,
    response: Response,
    db: DbSession,
    client: RaiderIoClient,
    _: CurrentUser,
) -> CharacterAddResult:
    try:
        result = await add_character(db, client, **body.model_dump())
    except (RaiderIoError, UnsupportedGameVersionError) as error:
        raise _http_error(error) from error
    await db.commit()
    await db.refresh(result.character)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return CharacterAddResult(
        character=CharacterRead.model_validate(result.character),
        created=result.created,
        guild_name=result.guild_name,
    )


@characters_router.get("/ranking", response_model=RankingRead)
async def character_ranking(
    db: DbSession,
    game_version: str = DEFAULT_VERSION.value,
    season: str | None = None,  # raider.io's slug; default: the current season
    guild: Annotated[list[str] | None, Query()] = None,  # repeatable: ?guild=A&guild=B
    guildless: bool = False,  # also take characters without a guild
    # All three are repeatable: ?class_name=Mage&class_name=Warrior&spec=Warrior:Arms
    class_name: Annotated[list[str] | None, Query(max_length=RANKING_MAX_FILTER_VALUES)] = None,
    spec: Annotated[list[str] | None, Query(max_length=RANKING_MAX_FILTER_VALUES)] = None,
    role: Annotated[
        list[Literal["all", "dps", "healer", "tank"]] | None,
        Query(max_length=RANKING_MAX_FILTER_VALUES),
    ] = None,
    # Repeatable: only these characters; a similar name when nobody is called exactly so.
    name: Annotated[list[str] | None, Query(max_length=RANKING_MAX_NAMES)] = None,
    best_per_class: bool = False,  # only the best matching character of every class
    # Repeatable: only characters of these realms (a name or a slug), in any region.
    realm: Annotated[list[str] | None, Query(max_length=RANKING_MAX_FILTER_VALUES)] = None,
    limit: Annotated[int, Query(ge=1, le=RANKING_MAX_LIMIT)] = RANKING_DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=RANKING_MAX_OFFSET)] = 0,
) -> RankingRead:
    """The best characters of a season, by overall, role or spec score.

    `class_name`, `spec` and `role` may be repeated: values of one parameter mean "any of them",
    and the three narrow each other. A spec is written `Class:Spec` (the bare name is enough with
    one class); a class without a chosen spec takes part with all its specs. A character is
    ranked by the best of the matching scores.

    The list is paged: `limit` rows after the first `offset`; `total` counts all matches.
    Without `guild` and `guildless` everybody is ranked. `in_top_cutoff` marks characters whose
    OVERALL score is in the top 0.1% of their region, whichever score the list is sorted by;
    `in_silver_cutoff` does the same for the top 1%.
    """
    try:
        result = await ranking.rank_characters(
            db,
            game_version=game_version,
            season=season,
            guild_names=guild or [],
            include_guildless=guildless,
            class_names=class_name or [],
            specs=spec or [],
            roles=role or [],
            names=name or [],
            realms=realm or [],
            best_per_class=best_per_class,
            limit=limit,
            offset=offset,
        )
    except (UnknownClassError, UnknownSpecError, ranking.RankFilterError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except ranking.UnknownSeasonError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return RankingRead.model_validate(result)


@characters_router.get("", response_model=list[CharacterRead])
async def list_characters(
    db: DbSession,
    game_version: str | None = None,  # optional filter: ?game_version=retail
    guild_id: int | None = None,  # optional filter: ?guild_id=1
    class_name: str | None = None,  # optional filter: ?class_name=Mage (case-insensitive)
    limit: Limit = DEFAULT_PAGE_SIZE,
    offset: Offset = 0,
) -> list[CharacterRead]:
    characters = await service.list_characters(
        db,
        game_version=game_version,
        guild_id=guild_id,
        class_name=class_name,
        limit=limit,
        offset=offset,
    )
    return [CharacterRead.model_validate(character) for character in characters]


@sync_runs_router.get("", response_model=list[SyncRunRead])
async def list_sync_runs(
    db: DbSession, limit: Limit = SYNC_RUNS_DEFAULT_LIMIT
) -> list[SyncRunRead]:
    """Recent bulk syncs, newest first. Handy to see when the data was last refreshed."""
    runs = await service.list_sync_runs(db, limit=limit)
    return [SyncRunRead.model_validate(run) for run in runs]


@uwf_router.get("", response_model=list[UwfKillRead])
async def list_uwf(
    db: DbSession,
    game_version: str | None = None,
    expansion: str | None = None,
    season: int | None = None,
) -> list[UwfKillRead]:
    """The whole history (it is small, so there is no pagination)."""
    return await uwf.list_kills(db, game_version=game_version, expansion=expansion, season=season)


@uwf_router.post(
    "/kills",
    response_model=UwfKillRead,
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"description": "The result existed and has been corrected"}},
)
async def add_uwf_kill(
    body: UwfKillCreate, response: Response, db: DbSession, _: CurrentUser
) -> UwfKillRead:
    try:
        kill_id, created = await uwf.save_kill(db, body)
    except uwf.UnknownSeasonError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    await db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    [saved] = await uwf.list_kills(db, kill_id=kill_id)
    return saved


@uwf_router.delete("/kills/{kill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_uwf_kill(kill_id: int, db: DbSession, _: CurrentUser) -> None:
    if not await uwf.delete_kill(db, kill_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Result not found")
    await db.commit()


@tournament_router.get("", response_model=TournamentRead)
async def get_tournament(
    db: DbSession,
    region: str,
    realm: str,
    guild: str,
    game_version: str = DEFAULT_VERSION.value,
    tournament_format: Annotated[
        ranking.TournamentFormat, Query(alias="format")
    ] = ranking.TournamentFormat.THREE_ROLES,
    top: Annotated[int, Query(ge=1, le=TOURNAMENT_MAX_TOP)] = TOURNAMENT_DEFAULT_TOP,
) -> TournamentRead:
    """The best players of one guild per role (see `format` for how the roles are split)."""
    try:
        found = await service.find_guild(
            db,
            game_version=game_version,
            region=parse_region(region).value,
            realm_slug=normalize_realm_slug(realm),
            name=guild,
        )
    except UnsupportedRegionError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GUILD_NOT_FOUND_DETAIL)
    try:
        result = await ranking.tournament(
            db, guild=found, tournament_format=tournament_format, top=top
        )
    except ranking.UnknownSeasonError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return TournamentRead.model_validate(result)


@raids_router.get("", response_model=list[RaidRead])
async def list_raids() -> list[RaidRead]:
    """The raids whose progress is tracked, oldest first."""
    return [
        RaidRead(slug=raid.slug, name=raid.name, is_current=raid is CURRENT_RAID) for raid in RAIDS
    ]


@raids_router.get("/progress", response_model=RaidProgressRead)
async def get_raid_progress(
    db: DbSession,
    raid: str | None = None,  # a slug from GET /raids; default: the current raid
    limit: Limit = RAID_PROGRESS_DEFAULT_LIMIT,
) -> RaidProgressRead:
    """Tracked guilds ranked by progress in a raid. Data is refreshed by the worker."""
    found = CURRENT_RAID if raid is None else find_raid(raid)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown raid")
    result = await raid_progress.list_raid_progress(db, raid_slug=found.slug, limit=limit)
    return RaidProgressRead(
        raid=RaidRead(slug=found.slug, name=found.name, is_current=found is CURRENT_RAID),
        total=result.total,
        updated_at=result.updated_at,
        entries=[RaidProgressEntryRead.model_validate(entry) for entry in result.entries],
    )


@forever_router.get("/progress", response_model=ForeverProgressRead)
async def forever_progress(
    db: DbSession,
    limit: Limit = FOREVER_PROGRESS_DEFAULT_LIMIT,
    offset: Offset = 0,
    tier: Annotated[int | None, Query(ge=FOREVER_FIRST_TIER)] = None,
) -> ForeverProgressRead:
    """WoW Forever guilds in one tier: bosses killed per raid, world rank and pulls."""
    try:
        progress = await forever.get_progress(db, limit=limit, offset=offset, tier=tier)
    except forever.ForeverTierNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return ForeverProgressRead(
        tier=progress.tier,
        tiers=progress.tiers,
        raids=[ForeverRaidRead.model_validate(raid) for raid in progress.raids],
        total=progress.total,
        updated_at=progress.updated_at,
        items=[
            ForeverProgressEntryRead(
                place=place,
                guild=row.guild.name,
                region=row.guild.region,
                ruleset=row.guild.realm_slug,
                kills=row.kills,
                world_rank=row.world_rank,
                pulls=row.pulls,
                pulls_incomplete=row.pulls_incomplete,
                cleared=row.cleared,
            )
            for place, row in enumerate(progress.rows, start=offset + 1)
        ],
    )
