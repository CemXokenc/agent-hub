import pytest

from app.modules.wow.utils import normalize_realm_slug


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Hellscream", "hellscream"),
        ("Tarren Mill", "tarren-mill"),
        ("  Twisting Nether ", "twisting-nether"),
        ("already-a-slug", "already-a-slug"),
    ],
)
def test_normalize_realm_slug(raw: str, expected: str) -> None:
    assert normalize_realm_slug(raw) == expected
