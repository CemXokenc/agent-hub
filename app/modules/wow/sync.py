"""Sync use case: raider.io -> our database.

This is orchestration: it connects the integration (raider.io) with the service (database).
It lives in its own file so that the CLI script today and the background worker tomorrow
call exactly the same code.

Like the service, it does NOT commit: the caller owns the transaction.
"""

from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.raider_io import fetch_guild
from app.modules.wow.models import Guild
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import upsert_characters, upsert_guild


@dataclass(frozen=True)
class SyncResult:
    guild: Guild
    characters_saved: int


async def sync_guild(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    region: str,
    realm: str,
    name: str,
) -> SyncResult:
    """Fetch a guild with its members from raider.io and store everything.

    Raises GuildNotFoundError / RaiderIoError. The network call happens BEFORE any database
    write, so a failed fetch leaves the database untouched.
    """
    profile = await fetch_guild(client, region=region, realm=realm, name=name)

    # Use the canonical name returned by raider.io, not what the user typed.
    guild = await upsert_guild(
        session, GuildCreate(region=region, realm_slug=realm, name=profile.name)
    )

    # Translate raider.io's shape into our own schema; this is the anti-corruption boundary.
    characters = [
        CharacterCreate(
            region=region,
            realm_slug=member.character.realm,
            name=member.character.name,
            class_name=member.character.class_name,
            active_spec=member.character.active_spec_name,
        )
        for member in profile.members
    ]
    saved = await upsert_characters(session, guild.id, characters)
    return SyncResult(guild=guild, characters_saved=saved)
