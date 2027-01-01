"""Reading the query string of the pages. A visitor can type anything, so every value is checked
here before it reaches the API (and the cache); a wrong value becomes a sentence, not an error."""

from collections.abc import Mapping
from dataclasses import dataclass

from starlette.datastructures import QueryParams

from app.modules.wow.constants import GUILD_NAME_MAX_LENGTH
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.rank_filters import SPEC_SEPARATOR, RankFilter, parse_rank_filter
from app.modules.wow.specs import (
    CLASS_SPECS,
    Role,
    canonical_class,
)
from app.web.constants import (
    ALL_GUILDS_WORD,
    GUILD_SEARCH_MAX_LENGTH,
    NO_GUILD_WORD,
    PAGE_DIGITS,
    RANK_MAX_GUILDS,
    TOURNAMENT_DEFAULT_FORMAT,
    TOURNAMENT_FORMATS,
    UWF_DEFAULT_VIEW,
    UWF_VIEWS,
    VERSION_COOKIE,
)


def parse_page(params: Mapping[str, str]) -> int:
    """The `page` of a paged list. A wrong value is the first page."""
    text = (params.get("page") or "").strip()
    page = int(text) if text.isdecimal() and len(text) <= PAGE_DIGITS else 1
    return max(page, 1)


@dataclass(frozen=True)
class RankQuery:
    """What the visitor asked on /wow/rank. `errors` is empty when the query can be sent."""

    page: int
    filters: RankFilter  # the chosen classes, specs and roles
    guilds_text: str  # the names joined with commas, for the form and the links; "": everybody
    guild_names: tuple[str, ...]  # real guild names only
    guildless: bool  # the list contained the "no guild" word
    errors: tuple[str, ...]


def parse_rank_query(params: QueryParams) -> RankQuery:
    errors: list[str] = []
    filters = _rank_filter(params, errors)

    # "all" says nothing (no names already means everybody); old links still hold it.
    words = [
        word
        for word in (part.strip() for part in (params.get("guilds") or "").split(","))
        if word and word.casefold() != ALL_GUILDS_WORD
    ]
    guildless = any(word.casefold() == NO_GUILD_WORD for word in words)
    names = tuple(word for word in words if word.casefold() != NO_GUILD_WORD)
    if len(names) > RANK_MAX_GUILDS:
        errors.append(f"At most {RANK_MAX_GUILDS} guilds at once.")
    if any(len(name) > GUILD_NAME_MAX_LENGTH for name in names):
        errors.append(f"A guild name is at most {GUILD_NAME_MAX_LENGTH} characters long.")
    return RankQuery(
        page=parse_page(params),
        filters=filters,
        guilds_text=",".join(words),
        guild_names=names,
        guildless=guildless,
        errors=tuple(errors),
    )


def available_roles(filters: RankFilter) -> tuple[Role, ...]:
    """The roles that the chosen classes and specs have; every role when no class is chosen."""
    if not filters.class_names:
        return tuple(Role)
    found = {
        spec.role
        for class_name in filters.class_names
        for spec in CLASS_SPECS[class_name]
        # A class without a chosen spec counts with all its specs.
        if (class_name, spec.name) in filters.specs
        or all(owner != class_name for owner, _ in filters.specs)
    }
    return tuple(role for role in Role if role in found)


def _values(params: QueryParams, key: str) -> list[str]:
    return [value.strip() for value in params.getlist(key) if value.strip()]


def _rank_filter(params: QueryParams, errors: list[str]) -> RankFilter:
    """The checkboxes of the form; a problem is added to `errors`.

    A spec of a class that is not chosen and a role that nothing chosen has are dropped, not
    reported: that is what the form sends without JavaScript after a box is unchecked.
    """
    try:
        classes = {canonical_class(name) for name in _values(params, "class")}
        specs = []
        for text in _values(params, "spec"):
            owner, separator, _ = text.rpartition(SPEC_SEPARATOR)
            if not separator or canonical_class(owner) in classes:
                specs.append(text)
        roles = [role.casefold() for role in _values(params, "role")]
        filters = parse_rank_filter(tuple(classes), specs, roles)
    except ValueError as error:  # also an unknown class or spec
        message = str(error)
        errors.append(f"{message[0].upper()}{message[1:]}.")
        return RankFilter()
    offered = available_roles(filters)
    return RankFilter(
        class_names=filters.class_names,
        specs=filters.specs,
        roles=tuple(role for role in filters.roles if role in offered),
    )


def parse_tournament_query(params: Mapping[str, str]) -> str:
    """The format. A wrong value is replaced by the default: the page has no free text."""
    tournament_format = params.get("format", TOURNAMENT_DEFAULT_FORMAT)
    if tournament_format not in TOURNAMENT_FORMATS:
        return TOURNAMENT_DEFAULT_FORMAT
    return tournament_format


def parse_uwf_query(params: Mapping[str, str]) -> tuple[str, str | None, int | None]:
    """(view, expansion, season); a wrong view or season number is ignored."""
    view = params.get("view", UWF_DEFAULT_VIEW)
    if view not in UWF_VIEWS:
        view = UWF_DEFAULT_VIEW
    expansion = (params.get("expansion") or "").strip() or None
    season_text = (params.get("season") or "").strip()
    season = int(season_text) if season_text.isdigit() and len(season_text) <= 3 else None
    return view, expansion, season


def parse_guild_page(params: Mapping[str, str]) -> tuple[int, bool]:
    """(page, show_all) of /wow/guilds."""
    return parse_page(params), params.get("all") == "1"


def parse_guild_version(params: Mapping[str, str], cookies: Mapping[str, str]) -> GameVersion:
    """The game version of /wow/guilds: the address, else a retail link, else the cookie."""
    asked = params.get("version")
    if asked is None and "raid" not in params:  # only retail links carry a raid
        asked = cookies.get(VERSION_COOKIE)
    return GameVersion.FOREVER if asked == GameVersion.FOREVER.value else DEFAULT_VERSION


def parse_tier(params: Mapping[str, str]) -> int | None:
    """The `tier` of the Forever table. A wrong value is the default tier."""
    text = (params.get("tier") or "").strip()
    tier = int(text) if text.isdecimal() and len(text) <= PAGE_DIGITS else 0
    return tier or None


def parse_guild_search(params: Mapping[str, str]) -> str:
    """The text of the search box on /wow/guilds, cut to a sane length."""
    return (params.get("q") or "").strip()[:GUILD_SEARCH_MAX_LENGTH]
