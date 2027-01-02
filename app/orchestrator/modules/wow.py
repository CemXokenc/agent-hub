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

from app.modules.wow.constants import (
    RANKING_DEFAULT_LIMIT,
    RANKING_MAX_FILTER_VALUES,
    RANKING_MAX_LIMIT,
    RANKING_MAX_NAMES,
    TOURNAMENT_DEFAULT_TOP,
    UWF_MAX_SEASON,
)
from app.modules.wow.raids import RAIDS
from app.modules.wow.rank_filters import SPEC_SEPARATOR, parse_rank_filter
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS, canonical_class
from app.modules.wow.utils import normalize_realm_slug
from app.orchestrator.constants import SPEC_ALIASES
from app.orchestrator.modules import AssistantModule, ToolArgumentError

TournamentFormatChoice = Literal["three_roles", "four_roles"]
UwfView = Literal["results", "champions", "stats"]
RoleChoice = Literal["tank", "healer", "dps"]
AnswerChoice = Literal["list", "winner"]


@dataclass(frozen=True)
class GuildsRequest:
    raid: str | None = None  # a slug; None is the current raid
    guilds: tuple[str, ...] = ()  # empty: all guilds
    cutting_edge: bool = False
    max_world_rank: int | None = None
    limit: int | None = None  # as asked (may exceed what is shown); None: the default


@dataclass(frozen=True)
class RankRequest:
    guilds: tuple[str, ...] = ()  # empty: all guilds
    guildless: bool = False
    class_names: tuple[str, ...] = ()
    specs: tuple[str, ...] = ()  # "Class:Spec"
    roles: tuple[str, ...] = ()
    character_names: tuple[str, ...] = ()  # the asked players, as written
    limit: int | None = None
    best_per_class: bool = False
    best_only: bool = False  # only whoever has the highest score
    realms: tuple[str, ...] = ()  # slugs; empty: all realms


@dataclass(frozen=True)
class CutoffsRequest:
    """The scores needed for the top 0.1% and 1%."""


@dataclass(frozen=True)
class TournamentRequest:
    tournament_format: TournamentFormatChoice = "three_roles"
    limit: int | None = None  # players of every role


@dataclass(frozen=True)
class UwfRequest:
    view: UwfView = "results"
    expansion: str | None = None
    season: int | None = None
    guild: str | None = None


WowRequest = GuildsRequest | RankRequest | TournamentRequest | UwfRequest | CutoffsRequest

_RAID_LIST = "; ".join(f"{raid.slug} = {raid.name}" for raid in RAIDS)
_CLASS_LIST = ", ".join(CLASS_NAMES)
# How users write raids in Ukrainian: without a hint the model may invent an English name.
_RAID_SPELLINGS = "Неруб-ар = nerubar-palace; Андермайн = liberation-of-undermine"


# How users call classes and specs: without the list the model takes slang for a guild name or
# loses the spec.
_CLASS_SLANG = (
    "дк=Death Knight, дх=Demon Hunter, друїд/дру=Druid, евокер=Evoker, хант=Hunter, "
    "монк=Monk, пал=Paladin, прист=Priest, рога=Rogue, шам=Shaman, лок/локи=Warlock, вар=Warrior"
)
_SPEC_SLANG = (
    "анхолі=Unholy, ретри/ретрі/ретро/ретрик/рпал=Retribution paladin, прот=Protection (a spec, "
    "not the tank role), холі=Holy, дц=Discipline, "
    "шп=Shadow, рестор=Restoration, баланс/сова=Balance, ферал=Feral, ведмідь=Guardian, "
    "мм=Marksmanship, бм=Beast Mastery"
)
# Numbers have no bounds in the schema: Groq would reject the whole call. Our code caps them.
_LIMIT_HINT = "Only if the user says how many"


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


def _positive(number: int | None) -> int | None:
    return number if number is not None and number > 0 else None


def _limit(number: int | None, default: int) -> int | None:
    """The default asked in so many words is the same as not asking."""
    number = _positive(number)
    return None if number == default else number


def _names(values: list[str] | None) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value.strip() for value in values or () if value.strip()))


def _classes_of_specs(class_names: list[str], specs: list[str]) -> tuple[list[str], list[str]]:
    """The classes and specs as parse_rank_filter wants them: every spec with a listed class.

    "Class:Spec" adds its class. A bare spec goes to the listed classes that have it; with no
    class listed, to every class that has it ("Unholy", "Protection"). Anything else is left as
    it is, for the parser to refuse.
    """
    listed = [canonical_class(name) for name in class_names]
    classes = list(listed)
    resolved: list[str] = []
    for text in specs:
        class_text, separator, spec_text = text.rpartition(SPEC_SEPARATOR)
        # The model sometimes passes the user's slang instead of the name.
        spec_text = SPEC_ALIASES.get(spec_text.strip().casefold(), spec_text)
        if separator:
            owners = [canonical_class(class_text)]
        else:
            owners = [
                name
                for name in listed or CLASS_SPECS
                if any(spec.name.casefold() == spec_text.casefold() for spec in CLASS_SPECS[name])
            ]
        classes += owners
        resolved += [f"{owner}{SPEC_SEPARATOR}{spec_text}" for owner in owners] or [text]
    return classes, resolved


def wow_guilds(
    raid: Annotated[
        RaidSlug | None,
        Field(
            description=f"Raid slug, omit for the current (latest) raid. Raids: {_RAID_LIST}. "
            f"In Ukrainian: {_RAID_SPELLINGS}"
        ),
    ] = None,
    guilds: Annotated[
        list[str] | None,
        Field(description="Only when asked about particular guilds; names in the nominative"),
    ] = None,
    cutting_edge: Annotated[
        bool | None,
        Field(
            description="Only guilds with Cutting Edge (CE, кромка): every mythic boss killed. "
            "To count one guild's CE use wow_uwf"
        ),
    ] = None,
    max_world_rank: Annotated[
        int | None,
        Field(
            description="Only guilds in the top N of the WORLD (топ 1000 світу): any N, it is "
            "not the number of rows"
        ),
    ] = None,
    limit: Annotated[
        int | None,
        Field(description=f"{_LIMIT_HINT} guilds of our ranking; at most {RANKING_MAX_LIMIT}"),
    ] = None,
) -> GuildsRequest:
    """Raid progress ranking of guilds: bosses killed, world rank, pulls."""
    max_world_rank = _positive(max_world_rank)
    # A filtered list is shown up to the maximum, so the maximum said by the model is no limit.
    filtered = bool(cutting_edge) or max_world_rank is not None
    return GuildsRequest(
        raid=_raid_slug(raid) if raid else None,
        guilds=_names(guilds),
        cutting_edge=bool(cutting_edge),
        max_world_rank=max_world_rank,
        limit=_limit(limit, RANKING_MAX_LIMIT if filtered else RANKING_DEFAULT_LIMIT),
    )


def wow_rank(
    guilds: Annotated[
        list[str] | None,
        Field(
            description="Only guilds the user names (proper names, in the nominative). Class or "
            "spec slang is never a guild"
        ),
    ] = None,
    include_guildless: Annotated[
        bool | None,
        Field(description="Also characters without a guild, next to the listed guilds"),
    ] = None,
    class_names: Annotated[
        list[str] | None,
        Field(
            description=f"Classes: {_CLASS_LIST}. In Ukrainian: {_CLASS_SLANG}",
            max_length=RANKING_MAX_FILTER_VALUES,
        ),
    ] = None,
    specs: Annotated[
        list[str] | None,
        Field(
            description=f"Specs as Class{SPEC_SEPARATOR}Spec, e.g. Mage{SPEC_SEPARATOR}Frost; "
            "their classes must be in class_names. A spec name without a class means every class "
            f"that has it. In Ukrainian: {_SPEC_SLANG}",
            max_length=RANKING_MAX_FILTER_VALUES,
        ),
    ] = None,
    roles: Annotated[
        list[RoleChoice] | None,
        Field(
            description="Only if the user names a role (танки, хіли, дд); a spec does not imply "
            "one. This filter has no melee or ranged; "
            "wow_tournament four_roles splits them"
        ),
    ] = None,
    character_names: Annotated[
        list[str] | None,
        Field(
            description="Only when asked about particular players (ріо у X, X чи Y). Names as "
            "the user wrote them, in the nominative; never translate them"
        ),
    ] = None,
    limit: Annotated[
        int | None,
        Field(
            description=f"{_LIMIT_HINT} characters (топ N). The word топ alone is not a number: "
            f"omit it, the default is {RANKING_DEFAULT_LIMIT}. At most {RANKING_MAX_LIMIT}"
        ),
    ] = None,
    best_per_class: Annotated[
        bool | None,
        Field(description="Only for the best player of EVERY class (кращий кожного класу)"),
    ] = None,
    answer: Annotated[
        AnswerChoice | None,
        Field(
            description="winner: the answer is ONE player (в кого більше ріо, X чи Y; хто "
            "найкращий монк). list: everything else (топ, найкращі, рейтинг, ріо у X)"
        ),
    ] = None,
    realms: Annotated[
        list[str] | None,
        Field(
            description="Only players of these realms (сервер). English realm names, e.g. "
            "Таррен Міл = Tarren Mill, Ревучий фіорд = Howling Fjord. A realm is never a guild",
            max_length=RANKING_MAX_FILTER_VALUES,
        ),
    ] = None,
) -> RankRequest:
    """Mythic+ rating (rio) of players: a ranking with filters, particular players, the best one."""
    try:
        classes, resolved = _classes_of_specs(class_names or [], specs or [])
        chosen = parse_rank_filter(classes, resolved, roles or ())
    except ValueError as error:  # an unknown class or spec, or a spec without its class
        raise ToolArgumentError(str(error)) from error
    # "The best of every class" of one class is one winner, whatever the model called it.
    of_one_class = bool(best_per_class) and len(chosen.class_names) == 1
    best_per_class = bool(best_per_class) and not of_one_class
    winner_only = of_one_class or (answer == "winner" and not best_per_class)
    return RankRequest(
        guilds=_names(guilds),
        guildless=bool(include_guildless),
        class_names=chosen.class_names,
        specs=tuple(f"{owner}{SPEC_SEPARATOR}{spec}" for owner, spec in chosen.specs),
        roles=tuple(role.value for role in chosen.roles),
        character_names=_names(character_names)[:RANKING_MAX_NAMES],
        # One row per class is everything there is: asking for that many is no limit. The
        # winner is chosen among all found, so a limit would only hide who else was compared.
        limit=None
        if winner_only or (best_per_class and (limit or 0) >= len(CLASS_NAMES))
        else _limit(limit, RANKING_DEFAULT_LIMIT),
        best_per_class=best_per_class,
        best_only=winner_only,
        realms=tuple(dict.fromkeys(map(normalize_realm_slug, _names(realms)))),
    )


def wow_tournament(
    tournament_format: Annotated[
        TournamentFormatChoice | None,
        Field(
            description="Omit unless the user asks to split DPS into melee and ranged (four_roles)"
        ),
    ] = None,
    limit: Annotated[
        int | None,
        Field(description=f"{_LIMIT_HINT} players per role; at most {TOURNAMENT_DEFAULT_TOP}"),
    ] = None,
) -> TournamentRequest:
    """The tournament of our guild: its best players of every role."""
    return TournamentRequest(
        tournament_format=tournament_format or "three_roles",
        limit=_limit(limit, TOURNAMENT_DEFAULT_TOP),
    )


def wow_uwf(
    view: Annotated[
        UwfView | None,
        Field(
            description="results (default, also for історія): ranking by season; "
            "champions: medal table (who won most); "
            "stats: best place and number of Cutting Edges of every guild"
        ),
    ] = None,
    expansion: Annotated[
        str | None, Field(description="English expansion name, e.g. Midnight")
    ] = None,
    season: Annotated[int | None, Field(ge=1, le=UWF_MAX_SEASON)] = None,
    guild: Annotated[
        str | None,
        Field(
            description="One guild's record over all seasons: how many Cutting Edges it has "
            "(скільки кромок), best place"
        ),
    ] = None,
) -> UwfRequest:
    """Ukrainian World First (UWF): the history of raid races of Ukrainian guilds."""
    guild = (guild or "").strip() or None
    view = view or "results"
    if guild and view == "results":
        view = "stats"  # a season table of one guild would lose everybody's places
    return UwfRequest(
        view=view, expansion=(expansion or "").strip() or None, season=season, guild=guild
    )


def wow_cutoffs() -> CutoffsRequest:
    """The Mythic+ score needed for the top 0.1% and top 1% (катоф, катфов, cutoff, "0.1")."""
    return CutoffsRequest()


WOW_MODULE = AssistantModule(
    name="World of Warcraft",
    description="Data about Ukrainian WoW guilds and their characters, not the whole world.",
    tools=(wow_guilds, wow_rank, wow_tournament, wow_uwf, wow_cutoffs),
    required_args={wow_rank.__name__: ("answer",)},
)
