"""Phrases for the manual eval of the agent and what each of them must lead to."""

from dataclasses import dataclass, replace

from app.orchestrator.agent import TextReply, ToolCall, TurnResult
from app.orchestrator.modules.wow import (
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
)


@dataclass(frozen=True)
class EvalCase:
    phrase: str
    expected: WowRequest | None  # None: no tool, a text answer


CASES: tuple[EvalCase, ...] = (
    EvalCase("Покажи прогрес гільдій у рейді", GuildsRequest()),
    EvalCase("Хто скільки босів убив у Nerub-ar Palace?", GuildsRequest("nerubar-palace")),
    EvalCase("прогрес по Андермайну", GuildsRequest("liberation-of-undermine")),
    EvalCase("guild progress in Manaforge Omega", GuildsRequest("manaforge-omega")),
    EvalCase("Топ гравців по рейтингу м+", RankRequest()),
    EvalCase("топ магів", RankRequest(class_names=("Mage",))),
    EvalCase("найкращі фрост маги", RankRequest(class_names=("Mage",), specs=("Mage:Frost",))),
    EvalCase("рейтинг хілів", RankRequest(roles=("healer",))),
    EvalCase("маги та варлоки", RankRequest(class_names=("Mage", "Warlock"))),
    EvalCase("танки гільдії Нехай Щастить", RankRequest(("Нехай Щастить",), roles=("tank",))),
    EvalCase("топ гравців без гільдії", RankRequest(guildless=True)),
    EvalCase(
        "ретри паладіни", RankRequest(class_names=("Paladin",), specs=("Paladin:Retribution",))
    ),
    EvalCase("покажи турнір", TournamentRequest()),
    EvalCase("турнір з поділом дд на мілі та рендж", TournamentRequest("four_roles")),
    EvalCase("історія UWF", UwfRequest()),
    EvalCase("хто найчастіше вигравав UWF?", UwfRequest("champions")),
    EvalCase("статистика UWF по гільдіях", UwfRequest("stats")),
    EvalCase("результати UWF за Midnight", UwfRequest(expansion="Midnight")),
    EvalCase("uwf Dragonflight 2 сезон", UwfRequest(expansion="Dragonflight", season=2)),
    EvalCase("Привіт! Що ти вмієш?", None),
    EvalCase("Яка погода в Києві?", None),
)


def _normalized(request: WowRequest) -> WowRequest:
    """The spelling of free-text values does not matter."""
    if isinstance(request, RankRequest):
        return replace(request, guilds=tuple(name.casefold() for name in request.guilds))
    if isinstance(request, UwfRequest) and request.expansion:
        return replace(request, expansion=request.expansion.casefold())
    return request


def passed(case: EvalCase, result: TurnResult) -> bool:
    outcome = result.outcome
    if case.expected is None:
        return isinstance(outcome, TextReply)
    return isinstance(outcome, ToolCall) and _normalized(outcome.request) == _normalized(
        case.expected
    )
