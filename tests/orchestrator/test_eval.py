import pytest

from app.orchestrator.agent import Rejected, TextReply, ToolCall, TurnResult
from app.orchestrator.modules.wow import (
    CutoffsRequest,
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
    wow_cutoffs,
    wow_guilds,
    wow_rank,
    wow_tournament,
    wow_uwf,
)
from scripts.eval_cases import CASES, EvalCase, passed, silently_wrong


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.phrase)
def test_expected_requests_are_what_the_tools_can_return(case: EvalCase) -> None:
    """A typo in a case would otherwise look like a mistake of the model."""
    expected: WowRequest | None = case.expected
    match expected:
        case GuildsRequest():
            assert expected == wow_guilds(
                expected.raid,
                list(expected.guilds),
                expected.cutting_edge,
                expected.max_world_rank,
                expected.limit,
            )
        case RankRequest():
            assert expected == wow_rank(
                list(expected.guilds),
                expected.guildless,
                list(expected.class_names),
                list(expected.specs),
                list(expected.roles),  # type: ignore[arg-type]
                list(expected.character_names),
                expected.limit,
                expected.best_per_class,
                "winner" if expected.best_only else None,
                list(expected.realms),
            )
        case CutoffsRequest():
            assert expected == wow_cutoffs()
        case TournamentRequest():
            assert expected == wow_tournament(expected.tournament_format, expected.limit)
        case UwfRequest():
            assert expected == wow_uwf(
                expected.view, expected.expansion, expected.season, expected.guild
            )


def test_spelling_of_free_text_does_not_matter() -> None:
    case = EvalCase("x", UwfRequest(expansion="Midnight"))

    assert passed(case, TurnResult(ToolCall(UwfRequest(expansion="midnight"))))


def test_wrong_tool_or_no_tool_fails() -> None:
    case = EvalCase("x", GuildsRequest())

    assert not passed(case, TurnResult(ToolCall(RankRequest())))
    assert not passed(case, TurnResult(TextReply("text")))


def test_a_case_without_a_tool_wants_text() -> None:
    case = EvalCase("x", None)

    assert passed(case, TurnResult(TextReply("text")))
    assert not passed(case, TurnResult(Rejected("no")))


def test_a_character_passes_when_one_of_the_spellings_is_right() -> None:
    case = EvalCase("x", RankRequest(character_names=("Skemy",)))
    guessed = RankRequest(character_names=("Скемі", "skemy"))

    assert passed(case, TurnResult(ToolCall(guessed)))
    assert not passed(case, TurnResult(ToolCall(RankRequest(character_names=("Skoma",)))))


def test_only_a_wrong_table_is_silently_wrong() -> None:
    case = EvalCase("x", None)

    assert silently_wrong(case, TurnResult(ToolCall(RankRequest())))
    assert not silently_wrong(case, TurnResult(TextReply("text")))
    assert not silently_wrong(case, TurnResult(Rejected("no")))
