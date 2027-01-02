"""Pydantic schemas: what the API accepts and returns.

Schemas are not the same thing as models. A model describes a database table, a schema
describes data going in or out. This keeps the public API independent of the database layout.
"""

from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
)

from app.modules.wow.constants import (
    CHARACTER_NAME_MAX_LENGTH,
    CLASS_NAME_MAX_LENGTH,
    EXPANSION_MAX_LENGTH,
    GUILD_NAME_MAX_LENGTH,
    PROGRESS_MAX_LENGTH,
    REALM_SLUG_MAX_LENGTH,
    SPEC_NAME_MAX_LENGTH,
    UWF_MAX_PULLS,
    UWF_MAX_SEASON,
    UWF_MAX_WORLD_RANK,
    UWF_REALM_SLUG_MAX_LENGTH,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.realms import display_realm_name
from app.modules.wow.regions import Region, UnsupportedRegionError, parse_region
from app.modules.wow.utils import normalize_realm_slug


def _normalize_game_version(value: str) -> str:
    try:
        return GameVersion(value.strip().lower()).value
    except ValueError as error:
        allowed = ", ".join(version.value for version in GameVersion)
        raise ValueError(f"unknown game version {value!r}, expected one of: {allowed}") from error


def _normalize_region(value: str) -> str:
    try:
        return parse_region(value).value
    except UnsupportedRegionError as error:
        # Pydantic only turns ValueError into a ValidationError.
        raise ValueError(str(error)) from error


# Reusable annotated types: validation rules are declared once and used in many schemas.
RegionStr = Annotated[str, AfterValidator(_normalize_region)]
RealmSlug = Annotated[str, AfterValidator(normalize_realm_slug)]
GameVersionStr = Annotated[str, AfterValidator(_normalize_game_version)]


class _WithRealmName(BaseModel):
    """Adds `realm_name` (for people) next to `realm_slug` (the identifier)."""

    realm_slug: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def realm_name(self) -> str:
        return display_realm_name(self.realm_slug)


class GuildAdd(BaseModel):
    """Request body of POST /guilds: a guild as a person types it."""

    model_config = ConfigDict(extra="forbid")

    game_version: GameVersionStr = DEFAULT_VERSION.value
    region: RegionStr
    realm: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=REALM_SLUG_MAX_LENGTH),
    ]
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=GUILD_NAME_MAX_LENGTH),
    ]


class CharacterAdd(GuildAdd):
    """Request body of POST /characters."""

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=CHARACTER_NAME_MAX_LENGTH
        ),
    ]


class GuildCreate(BaseModel):
    """Data required to store a guild."""

    game_version: GameVersionStr = DEFAULT_VERSION.value
    region: RegionStr
    realm_slug: RealmSlug
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=GUILD_NAME_MAX_LENGTH),
    ]


class GuildRead(_WithRealmName):
    """A guild as returned by the API.

    Deliberately NOT a subclass of GuildCreate: input rules (normalization, allowed game
    versions) must not be re-applied to data that is already stored, otherwise reading a
    row would fail whenever the rules change.
    """

    # from_attributes lets us build the schema directly from an ORM Guild object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    game_version: str
    region: str
    name: str
    is_tracked: bool
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CharacterCreate(BaseModel):
    """Data required to store a character (the guild link is passed separately)."""

    game_version: GameVersionStr = DEFAULT_VERSION.value
    region: RegionStr
    realm_slug: RealmSlug
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=CHARACTER_NAME_MAX_LENGTH
        ),
    ]
    class_name: str | None = Field(default=None, max_length=CLASS_NAME_MAX_LENGTH)
    active_spec: str | None = Field(default=None, max_length=SPEC_NAME_MAX_LENGTH)


class CharacterRead(_WithRealmName):
    """A character as returned by the API (plain types, see GuildRead)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    game_version: str
    region: str
    name: str
    class_name: str | None
    active_spec: str | None
    guild_id: int | None
    created_at: datetime
    updated_at: datetime


class RankedCharacterRead(_WithRealmName):
    """One line of a ranking."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    region: str
    class_name: str | None
    active_spec: str | None
    guild_name: str | None
    score: float  # the score the list is sorted by
    score_all: float  # the overall score
    in_top_cutoff: bool  # the overall score is in the top 0.1% of the region
    in_silver_cutoff: bool = False  # ... in the top 1% (true for the top 0.1% as well)
    # Growth of `score` since the weekly reset of the region (ranking only, not the tournament).
    weekly_gain: float | None = None


class RankingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    season: str | None  # None: no scores have been collected yet
    total: int  # how many characters match the filters, on all pages
    entries: list[RankedCharacterRead]
    # region -> the lowest overall score of the top 0.1% (what in_top_cutoff is compared with)
    cutoffs: dict[str, float] = Field(default_factory=dict)
    # The same for the top 1% (in_silver_cutoff).
    silver_cutoffs: dict[str, float] = Field(default_factory=dict)

    def leaders(self) -> list[RankedCharacterRead]:
        """The entries that share the highest score. `entries` are sorted by it."""
        return [entry for entry in self.entries if entry.score == self.entries[0].score]


class TournamentCategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str  # tank, healer, dps, melee or ranged
    entries: list[RankedCharacterRead]


class TournamentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    season: str | None
    guild_name: str
    categories: list[TournamentCategoryRead]


class RaidRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    slug: str
    name: str
    is_current: bool = False


class RaidProgressEntryRead(_WithRealmName):
    """One guild in the ranking of a raid."""

    model_config = ConfigDict(from_attributes=True)

    guild_name: str
    region: str
    difficulty: str  # normal, heroic or mythic
    bosses_killed: int
    bosses_total: int
    world_rank: int | None
    pulls: int | None  # on the boss being progressed; None: no data
    best_percent: float | None  # boss health left on the best pull; None: not to be shown


class RaidProgressRead(BaseModel):
    raid: RaidRead
    total: int
    updated_at: datetime | None  # when the data was refreshed last; None: never
    entries: list[RaidProgressEntryRead]


class GuildAddResult(BaseModel):
    guild: GuildRead
    characters_saved: int


class CharacterAddResult(BaseModel):
    character: CharacterRead
    created: bool  # False: it was already known and has just been refreshed
    guild_name: str | None  # as reported by raider.io, even if we do not store that guild


class SyncRunRead(BaseModel):
    """One bulk-sync run as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    items_total: int
    items_ok: int
    items_failed: int
    error: str | None
    details: list[dict[str, Any]]


ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=GUILD_NAME_MAX_LENGTH)
]


class UwfKillCreate(BaseModel):
    """One hand-entered UWF result (request body of POST /uwf/kills and one line of uwf.txt)."""

    model_config = ConfigDict(extra="forbid")

    game_version: GameVersionStr = DEFAULT_VERSION.value
    expansion: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=EXPANSION_MAX_LENGTH),
    ]
    season: int = Field(ge=1, le=UWF_MAX_SEASON)
    boss: ShortText | None = None  # required only for the first result of a new season
    region: RegionStr = Region.EU.value
    realm: Annotated[RealmSlug, Field(min_length=1, max_length=UWF_REALM_SLUG_MAX_LENGTH)]
    guild_name: ShortText
    world_rank: int = Field(ge=1, le=UWF_MAX_WORLD_RANK)
    pulls: int | None = Field(default=None, ge=1, le=UWF_MAX_PULLS)
    progress: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=PROGRESS_MAX_LENGTH),
        ]
        | None
    ) = None
    renamed_to_name: ShortText | None = None
    renamed_to_realm: Annotated[RealmSlug, Field(max_length=UWF_REALM_SLUG_MAX_LENGTH)] | None = (
        None
    )


class UwfKillRead(_WithRealmName):
    model_config = ConfigDict(from_attributes=True)

    id: int
    game_version: str
    expansion: str
    season: int
    boss: str
    region: str
    guild_name: str
    world_rank: int
    pulls: int | None
    progress: str | None
    renamed_to_name: str | None
    renamed_to_realm_slug: str | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def renamed_to_realm_name(self) -> str | None:
        slug = self.renamed_to_realm_slug
        return display_realm_name(slug) if slug else None


class ForeverRaidRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    short_name: str
    bosses: int


class ForeverProgressEntryRead(BaseModel):
    place: int
    guild: str
    region: str
    ruleset: str
    kills: list[int]  # per raid, in the order of `raids`
    world_rank: int | None
    pulls: int
    pulls_incomplete: bool  # show `*`: a killed boss has no pull data
    cleared: bool  # every boss of every raid is killed: show the cup


class ForeverProgressRead(BaseModel):
    tier: int | None  # the shown tier
    tiers: list[int]  # every tier that can be asked for
    raids: list[ForeverRaidRead]
    total: int
    updated_at: datetime | None
    items: list[ForeverProgressEntryRead]
