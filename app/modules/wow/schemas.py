"""Pydantic schemas: what the API accepts and returns.

Schemas are not the same thing as models. A model describes a database table, a schema
describes data going in or out. This keeps the public API independent of the database layout.
"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Region = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, min_length=2, max_length=8),
]


class GuildCreate(BaseModel):
    """Data required to store a guild."""

    region: Region
    realm_slug: str
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]

    @field_validator("realm_slug")
    @classmethod
    def normalize_realm_slug(cls, value: str) -> str:
        # Simplification: "Tarren Mill" -> "tarren-mill".
        # TODO: verify against how raider.io writes realms with apostrophes and diacritics.
        return value.strip().lower().replace(" ", "-")


class GuildRead(GuildCreate):
    """A guild as returned by the API."""

    # from_attributes lets us build the schema directly from an ORM Guild object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
