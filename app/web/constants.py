"""Constants of the website: the name, the pages, the limits and the decisions about the data."""

from dataclasses import dataclass
from pathlib import Path

from app.modules.wow.constants import (
    MAX_SCORE_FILTER,
    RANKING_MAX_LIMIT,
    TOURNAMENT_DEFAULT_TOP,
    TOURNAMENT_MAX_TOP,
)

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

# The name of the platform. The address of the site is a setting (SITE_HOST), not a constant.
SITE_NAME = "agent-hub"
SITE_TAGLINE = "A personal agent platform. The first module is a tracker of Ukrainian WoW guilds."

# Entries of the menus: (label, path). The header has the main row on every page and the WoW
# row on the WoW pages only.
NAV_MAIN = (
    ("Home", "/"),
    ("WoW", "/wow"),
    ("API", "/api"),  # served by Caddy from the API (deploy/Caddyfile): 404 in a local run
)
NAV_WOW = (
    ("Guilds", "/wow/guilds"),
    ("Rank", "/wow/rank"),
    ("Tournament", "/wow/tournament"),
    ("UWF", "/wow/uwf"),
)

# Answers of the API are kept in memory this long, so that a crowd does not reach the database
# of a small machine. The cache is bounded: a visitor can make up any number of query strings.
CACHE_TTL_SECONDS = 30.0
CACHE_MAX_ENTRIES = 256

# /wow/guilds: the page asks again this often (the worker refreshes the data every 20 minutes
# inside the raid window, so a shorter period would show nothing new).
GUILDS_POLL_SECONDS = 60
GUILDS_PAGE_SIZE = 20  # guilds on one page; `all=1` shows the whole list
GUILDS_PAGE_DIGITS = 4  # a `page` longer than this is not a page number
GUILDS_LIMIT = 200  # what the API gives at most; there are about a hundred tracked guilds
GUILD_SEARCH_MAX_LENGTH = 100

# /wow/rank
RANK_DEFAULT_TOP = 25
RANK_MAX_TOP = RANKING_MAX_LIMIT
RANK_DEFAULT_MIN_SCORE = 2000
RANK_MAX_MIN_SCORE = MAX_SCORE_FILTER
RANK_ROLES = ("all", "dps", "healer", "tank")
RANK_DEFAULT_ROLE = "all"
RANK_MAX_GUILDS = 10  # names in the `guilds` field
ALL_GUILDS_WORD = "all"
NO_GUILD_WORD = "none"  # in the list of guilds: also characters without a guild
TOP_MARKER = "🏆"  # the overall score is in the top 0.1% of the region (or a mythic full clear)
SILVER_MARKER = "🎖️"  # the overall score is in the top 1% of the region

# /wow/tournament
TOURNAMENT_DEFAULT_FORMAT = "three_roles"
TOURNAMENT_FORMATS = {
    "three_roles": "Tank / Healer / DPS",
    "four_roles": "Tank / Healer / Melee DPS / Ranged DPS",
}
TOURNAMENT_DEFAULT_TOP_SHOWN = TOURNAMENT_DEFAULT_TOP
TOURNAMENT_MAX_TOP_SHOWN = TOURNAMENT_MAX_TOP
TOURNAMENT_CATEGORY_LABELS = {
    "tank": "Tanks",
    "healer": "Healers",
    "dps": "DPS",
    "melee": "Melee DPS",
    "ranged": "Ranged DPS",
}


# The only guild that has a tournament. Same decision as TOURNAMENT_GUILD of the bots (a test
# keeps the two equal). Identity of a guild = region + realm + name.
@dataclass(frozen=True)
class TournamentGuild:
    region: str
    realm: str
    name: str


TOURNAMENT_GUILD = TournamentGuild(region="eu", realm="howling-fjord", name="Фортеця")

# /wow/uwf
UWF_VIEWS = {"results": "Results", "champions": "Champions", "stats": "Statistics"}
UWF_DEFAULT_VIEW = "results"

# Links in the footer. The same links as in the bots (a test keeps them equal).
SOURCE_CODE_URL = "https://github.com/CemXokenc/agent-hub"
TELEGRAM_BOT_URL = "https://t.me/uawowranking_bot"
DISCORD_BOT_INVITE_URL = (
    "https://discord.com/oauth2/authorize?client_id=1171424011897544704"
    "&scope=bot+applications.commands&permissions=85056"
)

# Shown when the API does not answer.
WOW_NOT_REACHABLE = "The data service is not answering right now. Try again in a minute."

# Headers added to every answer.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

# The age of an update in words: "12 min ago", "3 h ago", "2 d ago".
MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR
