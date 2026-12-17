"""Display names of realms whose name cannot be rebuilt from the slug."""

from app.modules.wow.utils import normalize_realm_slug

# Slug -> name. Only realms where title-casing the slug gives a wrong result. A missing entry is
# not an error (the name is just shown without punctuation); sync logs a warning about it.
REALM_NAMES: dict[str, str] = {
    "ahnqiraj": "Ahn'Qiraj",
    "alakir": "Al'Akir",
    "blades-edge": "Blade's Edge",
    "drakthul": "Drak'thul",
    "kaelthas": "Kael'thas",
    "kelthuzad": "Kel'Thuzad",
    "khazgoroth": "Khaz'goroth",
    "kiljaeden": "Kil'jaeden",
    "lightnings-blade": "Lightning's Blade",
    "pozzo-delleternità": "Pozzo dell'Eternità",
    "quelthalas": "Quel'Thalas",
    "veknilash": "Vek'nilash",
    "voljin": "Vol'jin",
    "zuljin": "Zul'jin",
}


def display_realm_name(slug: str) -> str:
    """The name to show to people: "tarren-mill" -> "Tarren Mill"."""
    return REALM_NAMES.get(slug) or slug.replace("-", " ").title()


def matches_display_name(name: str) -> bool:
    """Whether we would show this raider.io realm name exactly as raider.io writes it."""
    shown = display_realm_name(normalize_realm_slug(name))
    return shown == name.replace("\u2019", "'")
