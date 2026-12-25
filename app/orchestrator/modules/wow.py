"""The WoW module: four read-only tools, the free-text versions of the slash commands.

The docstrings and the argument descriptions are read by the model: they are a part of the prompt
and count against the token limit, so keep them short.

Every argument with a default also accepts null: models send it for "not set", and Groq rejects the
whole call if the schema does not allow it.

Imports only pure parts of app.modules.wow: no database here.
"""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field

from app.modules.wow.constants import RANKING_MAX_FILTER_VALUES, UWF_MAX_SEASON
from app.modules.wow.raids import RAIDS
from app.modules.wow.rank_filters import SPEC_SEPARATOR, parse_rank_filter
from app.modules.wow.specs import CLASS_NAMES
from app.orchestrator.modules import AssistantModule, ToolArgumentError

TournamentFormatChoice = Literal["three_roles", "four_roles"]
UwfView = Literal["results", "champions", "stats"]
RoleChoice = Literal["tank", "healer", "dps"]


@dataclass(frozen=True)
class GuildsRequest:
    raid: str | None = None  # a slug; None is the current raid


@dataclass(frozen=True)
class RankRequest:
    guilds: tuple[str, ...] = ()  # empty: all guilds
    guildless: bool = False
    class_names: tuple[str, ...] = ()
    specs: tuple[str, ...] = ()  # "Class:Spec"
    roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class TournamentRequest:
    tournament_format: TournamentFormatChoice = "three_roles"


@dataclass(frozen=True)
class UwfRequest:
    view: UwfView = "results"
    expansion: str | None = None
    season: int | None = None


WowRequest = GuildsRequest | RankRequest | TournamentRequest | UwfRequest

_RAID_LIST = "; ".join(f"{raid.slug} = {raid.name}" for raid in RAIDS)
_CLASS_LIST = ", ".join(CLASS_NAMES)
# How users write raids in Ukrainian: without a hint the model may invent an English name.
_RAID_SPELLINGS = "Неруб-ар = nerubar-palace; Андермайн = liberation-of-undermine"


# An enum in the schema restricts the model more than a list in prose does. The Python type stays a
# plain str, so a raid name from a provider that ignores the enum is still understood.
RaidSlug = Annotated[str, Field(json_schema_extra={"enum": [raid.slug for raid in RAIDS]})]


def _raid_slug(text: str) -> str:
    wanted = text.strip().casefold()
    for raid in RAIDS:
        if wanted in (raid.slug, raid.name.casefold()):
            return raid.slug
    known = ", ".join(raid.name for raid in RAIDS)
    raise ToolArgumentError(f"Unknown raid '{text}'. Raids: {known}.")


def wow_guilds(
    raid: Annotated[
        RaidSlug | None,
        Field(
            description=f"Raid slug, omit for the current (latest) raid. Raids: {_RAID_LIST}. "
            f"In Ukrainian: {_RAID_SPELLINGS}"
        ),
    ] = None,
) -> GuildsRequest:
    """Raid progress ranking of guilds: bosses killed, world rank, pulls."""
    return GuildsRequest(raid=_raid_slug(raid) if raid else None)


def wow_rank(
    guilds: Annotated[
        list[str] | None,
        Field(description="Guild names exactly as the user wrote them; omit for all guilds"),
    ] = None,
    include_guildless: Annotated[
        bool | None,
        Field(description="Also characters without a guild, next to the listed guilds"),
    ] = None,
    class_names: Annotated[
        list[str] | None,
        Field(description=f"Classes: {_CLASS_LIST}", max_length=RANKING_MAX_FILTER_VALUES),
    ] = None,
    specs: Annotated[
        list[str] | None,
        Field(
            description=f"Specs as Class{SPEC_SEPARATOR}Spec, e.g. Mage{SPEC_SEPARATOR}Frost; "
            "their classes must be in class_names",
            max_length=RANKING_MAX_FILTER_VALUES,
        ),
    ] = None,
    roles: Annotated[
        list[RoleChoice] | None,
        Field(description="Only if the user names a role; a spec does not imply one"),
    ] = None,
) -> RankRequest:
    """Mythic+ rating ranking of characters (players), with filters."""
    try:
        chosen = parse_rank_filter(class_names or (), specs or (), roles or ())
    except ValueError as error:  # an unknown class or spec, or a spec without its class
        raise ToolArgumentError(str(error)) from error
    return RankRequest(
        guilds=tuple(name.strip() for name in guilds or () if name.strip()),
        guildless=bool(include_guildless),
        class_names=chosen.class_names,
        specs=tuple(f"{owner}{SPEC_SEPARATOR}{spec}" for owner, spec in chosen.specs),
        roles=tuple(role.value for role in chosen.roles),
    )


def wow_tournament(
    tournament_format: Annotated[
        TournamentFormatChoice | None,
        Field(description="four_roles splits DPS into melee and ranged"),
    ] = None,
) -> TournamentRequest:
    """The tournament of our guild: its best players of every role."""
    return TournamentRequest(tournament_format=tournament_format or "three_roles")


def wow_uwf(
    view: Annotated[
        UwfView | None,
        Field(
            description="results: ranking by season; champions: medal table (who won most); "
            "stats: best place and number of Cutting Edges of every guild"
        ),
    ] = None,
    expansion: Annotated[
        str | None, Field(description="English expansion name, e.g. Midnight")
    ] = None,
    season: Annotated[int | None, Field(ge=1, le=UWF_MAX_SEASON)] = None,
) -> UwfRequest:
    """Ukrainian World First (UWF): the history of raid races of Ukrainian guilds."""
    return UwfRequest(
        view=view or "results", expansion=(expansion or "").strip() or None, season=season
    )


WOW_MODULE = AssistantModule(
    name="World of Warcraft",
    description="Data about Ukrainian WoW guilds and their characters.",
    tools=(wow_guilds, wow_rank, wow_tournament, wow_uwf),
)
