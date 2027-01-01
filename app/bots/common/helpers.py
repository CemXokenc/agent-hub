"""Small pure functions that every bot needs. No I/O, nothing platform-specific (no markup)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.bots.common.constants import (
    ALL_GUILDS_WORD,
    DISCORD_BOT_INVITE_URL,
    MINUTES_PER_DAY,
    MINUTES_PER_HOUR,
    NO_GUILD_WORD,
    SILVER_MARKER,
    SITE_URL,
    SOURCE_CODE_URL,
    TELEGRAM_BOT_URL,
    TOP_MARKER,
)
from app.modules.wow.constants import (
    BRONZE_MEDAL,
    FOREVER_RULESET_LABELS,
    GOLD_MEDAL,
    SILVER_MEDAL,
)
from app.modules.wow.schemas import (
    ForeverProgressEntryRead,
    ForeverRaidRead,
    RankedCharacterRead,
    RankingRead,
)
from app.modules.wow.specs import (
    CLASS_SPECS,
    UnknownClassError,
    UnknownSpecError,
    canonical_class,
    spec_index,
)


def medals_text(gold: int, silver: int, bronze: int) -> str:
    """The medals of a guild in one line: "🥇 8 · 🥈 2 · 🥉 0" (zeros are shown)."""
    return f"{GOLD_MEDAL} {gold} · {SILVER_MEDAL} {silver} · {BRONZE_MEDAL} {bronze}"


def age_text(then: datetime, now: datetime) -> str:
    """How long ago something happened: "just now", "12 min ago", "3 h ago", "2 d ago"."""
    minutes = max(int((now - then).total_seconds() // 60), 0)
    if minutes < 1:
        return "just now"
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} min ago"
    if minutes < MINUTES_PER_DAY:
        return f"{minutes // MINUTES_PER_HOUR} h ago"
    return f"{minutes // MINUTES_PER_DAY} d ago"


@dataclass(frozen=True)
class GuildFilter:
    names: list[str]  # real guild names only
    guildless: bool  # the list contained the "no guild" word


def parse_guilds(text: str) -> GuildFilter:
    """The `guilds` option of /rank: "all", or names separated by commas ("none" = no guild)."""
    names = [name.strip() for name in text.split(",") if name.strip()]
    guildless = any(name.casefold() == NO_GUILD_WORD for name in names)
    names = [n for n in names if n.casefold() not in (NO_GUILD_WORD, ALL_GUILDS_WORD)]
    return GuildFilter(names=names, guildless=guildless)


@dataclass(frozen=True)
class ClassSpecCheck:
    class_name: str | None  # the canonical class name, None when no class was asked for
    error: str | None  # a sentence for the user; None when the class and the spec are fine


def check_class_and_spec(class_name: str | None, spec: str | None) -> ClassSpecCheck:
    """Check the class and the spec of /rank before asking the API."""
    canonical: str | None = None
    try:
        canonical = canonical_class(class_name) if class_name else None
        if spec:
            if canonical is None:
                return ClassSpecCheck(None, "Choose a class to filter by a spec.")
            spec_index(canonical, spec)  # only to check it
    except (UnknownClassError, UnknownSpecError) as error:
        specs = ", ".join(s.name for s in CLASS_SPECS.get(canonical or "", ()))
        hint = f" Specs of {canonical}: {specs}." if canonical and specs else ""
        message = str(error)
        return ClassSpecCheck(canonical, f"{message[0].upper()}{message[1:]}.{hint}")
    return ClassSpecCheck(canonical, None)


def project_links(
    *,
    site: str = SITE_URL,
    source: str = SOURCE_CODE_URL,
    telegram: str = TELEGRAM_BOT_URL,
    discord: str = DISCORD_BOT_INVITE_URL,
) -> list[tuple[str, str]]:
    """(label, url) of every project link that is set; a link that is not set yet is skipped."""
    links = (
        ("Website", site),
        ("Source code", source),
        ("Telegram bot", telegram),
        ("Discord bot", discord),
    )
    return [(label, url) for label, url in links if url]


def weekly_gain_suffix(entry: RankedCharacterRead) -> str:
    """ " (+54.2)" after a score, or an empty string if the gain is unknown or zero."""
    return f" ({entry.weekly_gain:+.1f})" if entry.weekly_gain else ""


def cutoff_marker(entry: RankedCharacterRead) -> str:
    """The mark of the best cutoff the character is in, or an empty string."""
    if entry.in_top_cutoff:
        return TOP_MARKER
    return SILVER_MARKER if entry.in_silver_cutoff else ""


def cutoff_summary(ranking: RankingRead) -> str:
    """The season and the legend of the marks with the scores of each region, one per line."""
    gold = _with_scores(f"{TOP_MARKER} top 0.1%", ranking.cutoffs)
    silver = _with_scores(f"{SILVER_MARKER} top 1%", ranking.silver_cutoffs)
    return f"{ranking.season}\n{gold}\n{silver}"


def _with_scores(label: str, cutoffs: dict[str, float]) -> str:
    scores = ", ".join(f"{region.upper()} {score:g}" for region, score in sorted(cutoffs.items()))
    return f"{label}: {scores}" if scores else label


def page_count(total: int, page_size: int) -> int:
    """How many pages a list of `total` rows takes; an empty list still has one."""
    return max((total + page_size - 1) // page_size, 1)


def forever_details(entry: ForeverProgressEntryRead, raids: Sequence[ForeverRaidRead]) -> list[str]:
    """What follows the name of a WoW Forever guild: plain text, not escaped."""
    ruleset = FOREVER_RULESET_LABELS.get(entry.ruleset, entry.ruleset)
    parts = [f"{ruleset} {entry.region.upper()}"]
    parts.extend(
        f"{raid.short_name} {killed}/{raid.bosses}"
        for killed, raid in zip(entry.kills, raids, strict=True)
    )
    if entry.pulls:
        mark = "*" if entry.pulls_incomplete else ""
        parts.append(f"{entry.pulls}{mark} pulls")
    return parts
