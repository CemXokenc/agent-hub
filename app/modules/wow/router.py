"""HTTP endpoints of the WoW module.

The router is thin: parse the request, call the service, return the response.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.core.database import DbSession
from app.modules.wow import service
from app.modules.wow.schemas import GuildRead

router = APIRouter(prefix="/guilds", tags=["wow: guilds"])


@router.get("", response_model=list[GuildRead])
async def list_guilds(
    db: DbSession,
    # Pagination: without a limit, thousands of guilds would produce a huge response.
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[GuildRead]:
    guilds = await service.list_guilds(db, limit=limit, offset=offset)
    return [GuildRead.model_validate(guild) for guild in guilds]


@router.get("/{guild_id}", response_model=GuildRead)
async def get_guild(guild_id: int, db: DbSession) -> GuildRead:
    guild = await service.get_guild(db, guild_id)
    if guild is None:
        raise HTTPException(status_code=404, detail="Guild not found")
    return GuildRead.model_validate(guild)
