import pytest

from app.modules.wow.name_search import matching_names, spellings

KNOWN = ["skemy", "skemmy", "aaa", "сільвана", "sylvana"]


def test_a_cyrillic_name_gets_latin_spellings() -> None:
    assert spellings(["Скемі"]) == ["скемі", "skemi", "skemy"]
    assert spellings(["Skemy"]) == ["skemy"]


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("Skemy", ["skemy"]),  # exact: the similar "skemmy" is not added
        ("Скемі", ["skemy"]),  # transliterated exactly
        ("Скема", ["skemy"]),  # one letter of five
        ("Сільвана", ["сільвана"]),  # a Cyrillic character name wins over transliteration
        ("Zzzzz", []),
    ],
)
def test_matching_names(asked: str, found: list[str]) -> None:
    assert matching_names([asked], KNOWN) == found
