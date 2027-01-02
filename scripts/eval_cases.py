"""Phrases for the manual eval of the agent and what each of them must lead to."""

from dataclasses import dataclass, replace

from app.modules.wow.name_search import matching_names
from app.orchestrator.agent import TextReply, ToolCall, TurnResult
from app.orchestrator.constants import TOOL_RANK
from app.orchestrator.history import tool_summary
from app.orchestrator.modules.wow import (
    CutoffsRequest,
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
)


@dataclass(frozen=True)
class Earlier:
    """A finished turn before the phrase."""

    question: str
    answer: str
    tool: str | None = None
    args: dict[str, object] | None = None


@dataclass(frozen=True)
class EvalCase:
    phrase: str
    expected: WowRequest | None  # None: no tool, a text answer
    history: tuple[Earlier, ...] = ()


def _asked(question: str, tool: str, **args: object) -> tuple[Earlier, ...]:
    """A history of one earlier tool turn, as the service stores it."""
    return (Earlier(question, tool_summary(tool, args), tool, args),)


_DK = ("Death Knight",)
_UNHOLY = ("Death Knight:Unholy",)
_MAGES = _asked("топ магів", TOOL_RANK, class_names=["Mage"])
_PALADINS = _asked("топ паладінів", TOOL_RANK, class_names=["Paladin"])
_REFUSED = (Earlier("гравці з Тарен Мілл", "Я не вмію фільтрувати за сервером."),)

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
    # The first live test: numbers, slang, one player, filters of guilds.
    EvalCase("топ дк", RankRequest(class_names=_DK)),
    EvalCase("топ 50 дк", RankRequest(class_names=_DK, limit=50)),
    EvalCase("топ 10 анхолі дк", RankRequest(class_names=_DK, specs=_UNHOLY, limit=10)),
    EvalCase("топ анхоліків", RankRequest(class_names=_DK, specs=_UNHOLY)),
    EvalCase("скільки ріо у Скемі", RankRequest(character_names=("Skemy",))),
    EvalCase("гільдії з кромкою", GuildsRequest(cutting_edge=True)),
    EvalCase("хто найкращий монк", RankRequest(class_names=("Monk",), best_only=True)),
    EvalCase(
        "в кого більше ріо, Kodidru чи Яландо",
        RankRequest(character_names=("Kodidru", "Yaland"), best_only=True),
    ),
    EvalCase(
        "хто взяв кромку в Андермайні",
        GuildsRequest("liberation-of-undermine", cutting_edge=True),
    ),
    EvalCase("гільдії в топ 1000 світу", GuildsRequest(max_world_rank=1000)),
    EvalCase("топ 5 гільдій по прогресу", GuildsRequest(limit=5)),
    EvalCase("як там прогрес у Нехай Щастить?", GuildsRequest(guilds=("Нехай Щастить",))),
    EvalCase("скільки кромок у Нехай Щастить", UwfRequest("stats", guild="Нехай Щастить")),
    EvalCase("топ 3 кожної ролі в турнірі", TournamentRequest(limit=3)),
    EvalCase("маги та локи", RankRequest(class_names=("Mage", "Warlock"))),
    EvalCase("який там катфов", CutoffsRequest()),
    EvalCase("який там 0.1", CutoffsRequest()),
    EvalCase(
        "виведи мені найкращого м+ гравця кожного класу (списком з 13 рядків)",
        RankRequest(best_per_class=True),
    ),
    # What it cannot do: a text answer, not a table with the condition dropped.
    EvalCase("топ мілі дд", None),
    EvalCase("топ гравців з сервера Тарен Мілл", None),
    EvalCase("рейтинг гравців за минулий сезон", None),
    EvalCase("які гільдії ще не взяли кромку?", None),
    # Follow-ups.
    EvalCase("і тільки танків", RankRequest(class_names=("Paladin",), roles=("tank",)), _PALADINS),
    EvalCase("а топ 5?", RankRequest(class_names=("Mage",), limit=5), _MAGES),
    EvalCase("покажи прогрес гільдій", GuildsRequest(), _MAGES),
    EvalCase("чому?", None, _REFUSED),
    # Realms.
    EvalCase("топ гравців сервера Tarren Mill", RankRequest(realms=("tarren-mill",))),
    EvalCase(
        "топ магів на Ревучому фіорді",
        RankRequest(class_names=("Mage",), realms=("howling-fjord",)),
    ),
    EvalCase(
        "а тільки з Таррен Міл?",
        RankRequest(class_names=("Mage",), realms=("tarren-mill",)),
        history=_MAGES,
    ),
)


def _folded(names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(name.casefold() for name in names)


def _normalized(request: WowRequest) -> WowRequest:
    """The spelling of free-text values does not matter."""
    if isinstance(request, RankRequest | GuildsRequest):
        return replace(request, guilds=_folded(request.guilds))
    if isinstance(request, UwfRequest):
        return replace(
            request,
            expansion=request.expansion and request.expansion.casefold(),
            guild=request.guild and request.guild.casefold(),
        )
    return request


def passed(case: EvalCase, result: TurnResult) -> bool:
    outcome = result.outcome
    if case.expected is None:
        return isinstance(outcome, TextReply)
    if not isinstance(outcome, ToolCall):
        return False
    wanted, got = case.expected, outcome.request
    if isinstance(wanted, RankRequest) and isinstance(got, RankRequest) and wanted.character_names:
        # What matters is whether the search would find the player.
        players = [name.lower() for name in wanted.character_names]
        if matching_names(got.character_names, players) != sorted(players):
            return False
        got = replace(got, character_names=wanted.character_names)
    return _normalized(got) == _normalized(wanted)


def silently_wrong(case: EvalCase, result: TurnResult) -> bool:
    """The worst failure: the user gets a table, but not the one they asked for."""
    return isinstance(result.outcome, ToolCall) and not passed(case, result)
