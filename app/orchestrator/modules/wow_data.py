"""A request of a WoW tool -> the data from our REST API.

Separate from wow.py on purpose: the tools only describe what is asked, this module fetches it.
"""

from app.clients.api import ApiClient
from app.modules.wow.constants import API_MAX_LIMIT, RANKING_DEFAULT_LIMIT, RANKING_MAX_LIMIT
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.schemas import (
    RaidProgressRead,
    RankingRead,
    TournamentRead,
    UwfKillRead,
)
from app.orchestrator.constants import (
    TOOL_CUTOFFS,
    TOOL_GUILDS,
    TOOL_RANK,
    TOOL_TOURNAMENT,
    TOOL_UWF,
    TOURNAMENT_GUILD,
)
from app.orchestrator.modules.wow import (
    CutoffsRequest,
    GuildsRequest,
    RankRequest,
    TournamentRequest,
    UwfRequest,
    WowRequest,
)

WowData = RaidProgressRead | RankingRead | TournamentRead | list[UwfKillRead]

TOOL_NAMES: dict[type[WowRequest], str] = {
    GuildsRequest: TOOL_GUILDS,
    RankRequest: TOOL_RANK,
    TournamentRequest: TOOL_TOURNAMENT,
    UwfRequest: TOOL_UWF,
    CutoffsRequest: TOOL_CUTOFFS,
}


async def fetch(api: ApiClient, request: WowRequest) -> WowData:
    """Raises ApiError."""
    match request:
        case GuildsRequest():
            return await api.raid_progress(raid=request.raid, limit=API_MAX_LIMIT)
        case RankRequest():
            return await api.ranking(
                guilds=request.guilds,
                guildless=request.guildless,
                class_names=request.class_names,
                specs=request.specs,
                roles=request.roles,
                names=request.character_names,
                best_per_class=request.best_per_class,
                realms=request.realms,
                limit=min(request.limit or RANKING_DEFAULT_LIMIT, RANKING_MAX_LIMIT),
            )
        case TournamentRequest():
            return await api.tournament(
                region=TOURNAMENT_GUILD.region,
                realm=TOURNAMENT_GUILD.realm,
                guild=TOURNAMENT_GUILD.name,
                tournament_format=request.tournament_format,
            )
        case CutoffsRequest():
            # The ranking carries the cutoffs; one row is the smallest page.
            return await api.ranking(
                guilds=(), guildless=False, class_names=(), specs=(), roles=(), limit=1
            )
        case UwfRequest():
            # The whole history: the view, expansion, season and guild are applied by the renderer.
            return await api.uwf_kills(game_version=DEFAULT_VERSION.value)
