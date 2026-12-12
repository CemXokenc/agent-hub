"""Small pure helpers shared by the WoW module (no database, no network)."""


def normalize_realm_slug(value: str) -> str:
    """Turn a realm name into a slug: "Tarren Mill" -> "tarren-mill".

    One function used by every schema that has a realm, so guilds and characters
    always end up with the same representation of the same realm.

    TODO: verify against how raider.io writes realms with apostrophes and diacritics.
    """
    return value.strip().lower().replace(" ", "-")
