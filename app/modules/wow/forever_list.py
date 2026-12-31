"""Reading the start lists of WoW Forever guilds. Pure functions."""

import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import unquote

from app.modules.wow.constants import FOREVER_RULESET_LABELS

# wowhub links every guild it can identify to raider.io (two host spellings are used).
_RAIDER_IO_GUILD = re.compile(
    r"https://forever\.raider(?:\.io|io\.com)/guilds/(eu|us)/(pvp-rp|pvp|normal|rp)/"
    r"([^\"'<>?#/\s]+)"
)
_NOTE = re.compile(r"\s*\([^)]*\)$")  # "Will or Death (WOD)"


@dataclass(frozen=True)
class ForeverEntry:
    ruleset: str
    name: str
    region: str | None = None  # None: not known, ask raider.io


def parse_owner_list(text: str) -> list[ForeverEntry]:
    """Lines like "PvP - ATB"; raises ValueError on a line that is something else."""
    entries = []
    for line in filter(None, (raw.strip() for raw in text.splitlines())):
        label, separator, name = line.partition(" - ")
        ruleset = FOREVER_RULESET_LABELS.get(label.strip().lower())
        if not separator or ruleset is None:
            raise ValueError(f"Not a guild line: {line!r}")
        entries.append(ForeverEntry(ruleset=ruleset, name=_NOTE.sub("", name.strip())))
    return entries


def parse_wowhub(html: str) -> list[ForeverEntry]:
    return [
        ForeverEntry(region=region, ruleset=ruleset, name=unquote(unescape(name)).strip())
        for region, ruleset, name in _RAIDER_IO_GUILD.findall(html)
    ]


def merge_entries(*lists: list[ForeverEntry]) -> list[ForeverEntry]:
    """One entry per ruleset and name (any case); a known region wins over an unknown one."""
    merged: dict[tuple[str, str, str | None], ForeverEntry] = {}
    entries = [entry for one in lists for entry in one]
    known = {(e.ruleset, e.name.lower()) for e in entries if e.region}
    for entry in entries:
        if entry.region is None and (entry.ruleset, entry.name.lower()) in known:
            continue
        merged.setdefault((entry.ruleset, entry.name.lower(), entry.region), entry)
    return list(merged.values())
