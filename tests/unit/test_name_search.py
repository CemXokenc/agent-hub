import pytest

from app.modules.wow.name_search import matching_names, name_notes, spellings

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


@pytest.mark.parametrize("second", ["Яланд", "Яландо", "Yaland"])
def test_every_name_is_matched_on_its_own(second: str) -> None:
    known = ["kodidru", "yaland", "aaa"]

    assert matching_names(["Kodidru", second], known) == ["kodidru", "yaland"]


def test_similar_and_missing_names_are_noted() -> None:
    asked = ["Kodidru", "Яландо", "Zzzzz"]

    assert name_notes(asked, ["Yaland", "Kodidru"], complete=True) == [
        "Similar name, not exact: Yaland",
        "Not in these results: Zzzzz",
    ]
    # A cut list: the name may only be below the shown rows.
    assert name_notes(["Kodidru", "Zzzzz"], ["Kodidru"], complete=False) == []
