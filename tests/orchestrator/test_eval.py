import pytest

from app.orchestrator.agent import Rejected, TextReply, ToolCall, TurnResult
from app.orchestrator.modules.wow import (
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
    wow_guilds,
    wow_rank,
)
from scripts.eval_cases import CASES, EvalCase, passed


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.phrase)
def test_expected_requests_are_what_the_tools_can_return(case: EvalCase) -> None:
    """A typo in a case would otherwise look like a mistake of the model."""
    expected: WowRequest | None = case.expected
    match expected:
        case GuildsRequest():
            assert wow_guilds(expected.raid) == expected
        case RankRequest():
            assert expected == wow_rank(
                list(expected.guilds),
                expected.guildless,
                list(expected.class_names),
                list(expected.specs),
                list(expected.roles),  # type: ignore[arg-type]
            )
        case TournamentRequest() | UwfRequest() | None:
            pass  # their values are Literal types, mypy checks them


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
