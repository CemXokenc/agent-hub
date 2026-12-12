"""Pydantic schemas: what the API accepts and returns.

Schemas are not the same thing as models. A model describes a database table, a schema
describes data going in or out. This keeps the public API independent of the database layout.
"""

from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.modules.wow.utils import normalize_realm_slug

# Reusable annotated types: validation rules are declared once and used in many schemas.
Region = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=2, max_length=8)
]
RealmSlug = Annotated[str, AfterValidator(normalize_realm_slug)]


class GuildCreate(BaseModel):
    """Data required to store a guild."""

    region: Region
    realm_slug: RealmSlug
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class GuildRead(GuildCreate):
    """A guild as returned by the API."""

    # from_attributes lets us build the schema directly from an ORM Guild object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_tracked: bool
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CharacterCreate(BaseModel):
    """Data required to store a character (the guild link is passed separately)."""

    region: Region
    realm_slug: RealmSlug
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    class_name: str | None = Field(default=None, max_length=50)
    active_spec: str | None = Field(default=None, max_length=50)


class CharacterRead(CharacterCreate):
    """A character as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    guild_id: int | None
    created_at: datetime
    updated_at: datetime


class SyncRunRead(BaseModel):
    """One bulk-sync run as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    guilds_total: int
    guilds_ok: int
    guilds_failed: int
    error: str | None
    details: list[dict[str, Any]]
