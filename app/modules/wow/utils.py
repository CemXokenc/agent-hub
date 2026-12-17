"""Small pure helpers shared by the WoW module (no database, no network)."""

import unicodedata


def normalize_realm_slug(value: str) -> str:
    """Turn a realm name into a slug: "Tarren Mill" -> "tarren-mill", "Quel'Thalas" -> "quelthalas".

    Apostrophes are dropped (raider.io answers 400 for them), diacritics are kept.
    The database trigger in models.py applies the same rule.

    One function used by every schema that has a realm, so guilds and characters
    always end up with the same representation of the same realm.
    """
    return value.strip().lower().replace("'", "").replace("\u2019", "").replace(" ", "-")


def realm_key(value: str) -> str:
    """Loose form of a realm for COMPARING spellings: "Quel'Thalas" == "quelthalas".

    Never store it: it is only for matching a display name from raider.io with a stored slug.
    """
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed.lower() if char.isalnum())
