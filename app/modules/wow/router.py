"""HTTP endpoints of the WoW module.

The router is thin: parse the request, call the service, return the response.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.core.database import DbSession
from app.integrations.dependencies import RaiderIoClient
from app.integrations.raider_io import CharacterNotFoundError, GuildNotFoundError, RaiderIoError
from app.modules.auth.dependencies import CurrentUser
from app.modules.wow import service, uwf
from app.modules.wow.game_versions import UnsupportedGameVersionError
from app.modules.wow.schemas import (
    CharacterAdd,
    CharacterAddResult,
    CharacterRead,
    GuildAdd,
    GuildAddResult,
    GuildRead,
    SyncRunRead,
    UwfKillCreate,
    UwfKillRead,
)
from app.modules.wow.sync import add_character, sync_guild

# Pagination parameters, declared once and reused by every list endpoint.
# Without a limit, thousands of rows would produce a huge response.
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]

guilds_router = APIRouter(prefix="/guilds", tags=["wow: guilds"])
characters_router = APIRouter(prefix="/characters", tags=["wow: characters"])
sync_runs_router = APIRouter(prefix="/sync-runs", tags=["wow: sync"])
uwf_router = APIRouter(prefix="/uwf", tags=["wow: uwf"])


def _http_error(error: Exception) -> HTTPException:
    """Translate domain errors into HTTP answers."""
    if isinstance(error, GuildNotFoundError | CharacterNotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, UnsupportedGameVersionError):
        return HTTPException(status_code=422, detail=str(error))
    return HTTPException(status_code=502, detail=str(error))  # raider.io itself failed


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
    limit: Limit = 50,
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
        raise HTTPException(status_code=404, detail="Guild not found")
    return GuildRead.model_validate(guild)


@guilds_router.get("/{guild_id}/characters", response_model=list[CharacterRead])
async def list_guild_characters(
    guild_id: int, db: DbSession, limit: Limit = 50, offset: Offset = 0
) -> list[CharacterRead]:
    # Distinguish "guild does not exist" (404) from "guild exists but has no characters" ([]).
    if await service.get_guild(db, guild_id) is None:
        raise HTTPException(status_code=404, detail="Guild not found")
    characters = await service.list_characters(db, guild_id=guild_id, limit=limit, offset=offset)
    return [CharacterRead.model_validate(character) for character in characters]


@characters_router.post(
    "",
    response_model=CharacterAddResult,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The character was already known and is refreshed"}},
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


@characters_router.get("", response_model=list[CharacterRead])
async def list_characters(
    db: DbSession,
    game_version: str | None = None,  # optional filter: ?game_version=retail
    guild_id: int | None = None,  # optional filter: ?guild_id=1
    class_name: str | None = None,  # optional filter: ?class_name=Mage (case-insensitive)
    limit: Limit = 50,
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
async def list_sync_runs(db: DbSession, limit: Limit = 20) -> list[SyncRunRead]:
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
    responses={200: {"description": "The result existed and has been corrected"}},
)
async def add_uwf_kill(
    body: UwfKillCreate, response: Response, db: DbSession, _: CurrentUser
) -> UwfKillRead:
    try:
        kill_id, created = await uwf.save_kill(db, body)
    except uwf.UnknownSeasonError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    await db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    [saved] = await uwf.list_kills(db, kill_id=kill_id)
    return saved


@uwf_router.delete("/kills/{kill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_uwf_kill(kill_id: int, db: DbSession, _: CurrentUser) -> None:
    if not await uwf.delete_kill(db, kill_id):
        raise HTTPException(status_code=404, detail="Result not found")
    await db.commit()
