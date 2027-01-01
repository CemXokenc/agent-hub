"""Constants of the raider.io integration that are decisions of the code."""

from http import HTTPStatus

# The longest wait for one answer of raider.io.
REQUEST_TIMEOUT_SECONDS = 30

# What raider.io writes in a 403 answer when the owner hides the character ("Profile is private").
# Compared in lower case, as a prefix: any other 403 is not a private profile.
PRIVATE_PROFILE_MESSAGE = "profile is private"
# Compared the same way: raider.io may answer a missing resource with a 400 instead of a 404.
NOT_FOUND_MESSAGE = "could not find"

RAIDER_IO_BASE_URL = "https://raider.io/api/v1"

# Endpoints.
GUILD_PROFILE_PATH = "/guilds/profile"
CHARACTER_PROFILE_PATH = "/characters/profile"
SEASON_CUTOFFS_PATH = "/mythic-plus/season-cutoffs"
BOSS_ATTEMPTS_PATH = "/live-tracking/guild/boss-attempts"
LIVE_RAID_PROGRESS_PATH = "/live-tracking/guild/raid-progress"
LIVE_RAID_PULLS_PATH = "/live-tracking/guild/raid-pulls"

# The `fields` of the profile endpoints: what raider.io adds to the answer.
GUILD_MEMBERS_FIELDS = "members"
# Without raid slugs raider.io answers only with the raids of the current expansion, so the
# client appends them to each field: "raid_progression:<slug>:<slug>".
GUILD_RAID_FIELDS = ("raid_rankings", "raid_progression")
# Per boss kill dates: "raid_encounters:<slug>:<difficulty>".
GUILD_ENCOUNTERS_FIELD = "raid_encounters"
CHARACTER_PROFILE_FIELDS = "guild,mythic_plus_scores_by_season:current"

# Boss attempts: every pull of the latest boss, up to its kill.
BOSS_ATTEMPTS_BOSS = "latest"
BOSS_ATTEMPTS_PERIOD = "until_kill"

# Retries (resilience.py): statuses worth another attempt, and the pauses between attempts.
RETRY_STATUSES = frozenset(
    {
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    }
)
RETRY_DELAYS_SECONDS = (5, 20, 60)
# Never wait longer than this for a server-provided Retry-After value.
MAX_RETRY_AFTER_SECONDS = 120.0

# WoW Forever has its own raider.io and Warcraft Logs hosts.
RAIDER_IO_FOREVER_BASE_URL = "https://forever.raiderio.com/api/v1"
WCL_BASE_URL = "https://forever.warcraftlogs.com"
WCL_TOKEN_PATH = "/oauth/token"
WCL_GRAPHQL_PATH = "/api/v2/client"
# The hourly budget is in points (the API reports it); this only spaces the requests.
WCL_MAX_REQUESTS = 60
WCL_WINDOW_SECONDS = 60.0
WCL_REPORTS_PER_PAGE = 25
WCL_MAX_PAGES = 40
# Stop reading reports when fewer points are left: one guild with 54 reports took 59.
WCL_POINTS_RESERVE = 100
