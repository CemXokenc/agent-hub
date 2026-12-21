"""Reading the query string of the pages. A visitor can type anything, so every value is checked
here before it reaches the API (and the cache); a wrong value becomes a sentence, not an error."""

from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.wow.constants import GUILD_NAME_MAX_LENGTH
from app.modules.wow.specs import CLASS_SPECS, UnknownClassError, canonical_class
from app.web.constants import (
    ALL_GUILDS_WORD,
    GUILD_SEARCH_MAX_LENGTH,
    GUILDS_PAGE_DIGITS,
    NO_GUILD_WORD,
    RANK_DEFAULT_MIN_SCORE,
    RANK_DEFAULT_ROLE,
    RANK_DEFAULT_TOP,
    RANK_MAX_GUILDS,
    RANK_MAX_MIN_SCORE,
    RANK_MAX_TOP,
    RANK_ROLES,
    TOURNAMENT_DEFAULT_FORMAT,
    TOURNAMENT_DEFAULT_TOP_SHOWN,
    TOURNAMENT_FORMATS,
    TOURNAMENT_MAX_TOP_SHOWN,
    UWF_DEFAULT_VIEW,
    UWF_VIEWS,
)


def _int_in_range(
    text: str | None, *, default: int, low: int, high: int, what: str, errors: list[str]
) -> int:
    """An integer from the query string; empty: the default; outside the range: an error."""
    if text is None or not text.strip():
        return default
    try:
        number = int(text.strip())
    except ValueError:
        errors.append(f"{what} must be a whole number.")
        return default
    if not low <= number <= high:
        errors.append(f"{what} must be from {low} to {high}.")
        return default
    return number


@dataclass(frozen=True)
class RankQuery:
    """What the visitor asked on /wow/rank. `errors` is empty when the query can be sent."""

    top: int
    class_name: str | None  # the canonical class name
    spec: str | None  # the canonical spec name; needs a class
    role: str
    min_score: int
    guilds_text: str  # as typed, shown back in the form
    guild_names: tuple[str, ...]  # real guild names only
    guildless: bool  # the list contained the "no guild" word
    errors: tuple[str, ...]


def parse_rank_query(params: Mapping[str, str]) -> RankQuery:
    errors: list[str] = []
    top = _int_in_range(
        params.get("top"),
        default=RANK_DEFAULT_TOP,
        low=1,
        high=RANK_MAX_TOP,
        what="Top",
        errors=errors,
    )
    min_score = _int_in_range(
        params.get("rio"),
        default=RANK_DEFAULT_MIN_SCORE,
        low=0,
        high=RANK_MAX_MIN_SCORE,
        what="Minimal rating",
        errors=errors,
    )
    role = (params.get("role") or RANK_DEFAULT_ROLE).strip().casefold()
    if role not in RANK_ROLES:
        errors.append(f"Role must be one of: {', '.join(RANK_ROLES)}.")
        role = RANK_DEFAULT_ROLE

    class_name, spec = _class_and_spec(params.get("class"), params.get("spec"), errors)

    guilds_text = (params.get("guilds") or "").strip() or ALL_GUILDS_WORD
    words = [word.strip() for word in guilds_text.split(",") if word.strip()]
    guildless = any(word.casefold() == NO_GUILD_WORD for word in words)
    names = tuple(w for w in words if w.casefold() not in (NO_GUILD_WORD, ALL_GUILDS_WORD))
    if len(names) > RANK_MAX_GUILDS:
        errors.append(f"At most {RANK_MAX_GUILDS} guilds at once.")
    if any(len(name) > GUILD_NAME_MAX_LENGTH for name in names):
        errors.append(f"A guild name is at most {GUILD_NAME_MAX_LENGTH} characters long.")
    return RankQuery(
        top=top,
        class_name=class_name,
        spec=spec,
        role=role,
        min_score=min_score,
        guilds_text=guilds_text,
        guild_names=names,
        guildless=guildless,
        errors=tuple(errors),
    )


def _class_and_spec(
    class_text: str | None, spec_text: str | None, errors: list[str]
) -> tuple[str | None, str | None]:
    """The canonical class and spec; a problem is added to `errors` (the same words as the bots)."""
    class_input = (class_text or "").strip()
    spec_input = (spec_text or "").strip()
    if not class_input:
        if spec_input:
            errors.append("Choose a class to filter by a spec.")
        return None, None
    try:
        canonical = canonical_class(class_input)
    except UnknownClassError:
        errors.append(f"Unknown class '{class_input}'.")
        return None, None
    if not spec_input:
        return canonical, None
    for spec in CLASS_SPECS[canonical]:
        if spec.name.casefold() == spec_input.casefold():
            return canonical, spec.name
    names = ", ".join(spec.name for spec in CLASS_SPECS[canonical])
    errors.append(f"{canonical} has no spec '{spec_input}'. Specs of {canonical}: {names}.")
    return canonical, None


def parse_tournament_query(params: Mapping[str, str]) -> tuple[str, int]:
    """(format, top). A wrong value is replaced by the default: the page has no free text."""
    tournament_format = params.get("format", TOURNAMENT_DEFAULT_FORMAT)
    if tournament_format not in TOURNAMENT_FORMATS:
        tournament_format = TOURNAMENT_DEFAULT_FORMAT
    errors: list[str] = []
    top = _int_in_range(
        params.get("top"),
        default=TOURNAMENT_DEFAULT_TOP_SHOWN,
        low=1,
        high=TOURNAMENT_MAX_TOP_SHOWN,
        what="Top",
        errors=errors,
    )
    return tournament_format, top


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
    """(page, show_all) of /wow/guilds. A wrong page is the first page."""
    text = (params.get("page") or "").strip()
    page = int(text) if text.isdigit() and len(text) <= GUILDS_PAGE_DIGITS else 1
    return max(page, 1), params.get("all") == "1"


def parse_guild_search(params: Mapping[str, str]) -> str:
    """The text of the search box on /wow/guilds, cut to a sane length."""
    return (params.get("q") or "").strip()[:GUILD_SEARCH_MAX_LENGTH]
