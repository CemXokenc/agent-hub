import pytest

from app.modules.wow.realms import REALM_NAMES, display_realm_name, matches_display_name
from app.modules.wow.utils import normalize_realm_slug


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Quel'Thalas", "quelthalas"),
        ("Blade\u2019s Edge", "blades-edge"),
        ("Pozzo dell'Eternità", "pozzo-delleternità"),
        ("Tarren Mill", "tarren-mill"),
    ],
)
def test_slug_drops_apostrophes_and_keeps_diacritics(name: str, slug: str) -> None:
    assert normalize_realm_slug(name) == slug


def test_every_listed_name_matches_its_slug() -> None:
    for slug, name in REALM_NAMES.items():
        assert normalize_realm_slug(name) == slug


def test_display_name_and_the_fallback() -> None:
    assert display_realm_name("quelthalas") == "Quel'Thalas"
    assert display_realm_name("tarren-mill") == "Tarren Mill"
    assert matches_display_name("Twisting Nether")
    assert not matches_display_name("Azjol-Nerub")
