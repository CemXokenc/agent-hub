"""HTTP endpoints of the WoW module.

The router is thin: parse the request, call the service, return the response.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.core.database import DbSession
from app.modules.wow import service
from app.modules.wow.schemas import CharacterRead, GuildRead, SyncRunRead

# Pagination parameters, declared once and reused by every list endpoint.
# Without a limit, thousands of rows would produce a huge response.
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]

guilds_router = APIRouter(prefix="/guilds", tags=["wow: guilds"])
characters_router = APIRouter(prefix="/characters", tags=["wow: characters"])
sync_runs_router = APIRouter(prefix="/sync-runs", tags=["wow: sync"])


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
