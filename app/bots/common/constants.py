"""Constants shared by the bots: the API they talk to and decisions about the data.

Limits and decisions of one platform live in that bot's own constants.py.
"""

from dataclasses import dataclass

# A bot waits this long for the API.
API_TIMEOUT_SECONDS = 10

# Endpoints of the API the bots talk to.
UWF_PATH = "/uwf"
RANKING_PATH = "/characters/ranking"
TOURNAMENT_PATH = "/tournament"
RAIDS_PATH = "/raids"
RAID_PROGRESS_PATH = "/raids/progress"

# The age of an update in words: "12 min ago", "3 h ago", "2 d ago".
MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR

# /guilds
GUILDS_MAX_LIMIT = 200  # what the API gives at most

# /rank
RANK_DEFAULT_MIN_SCORE = 2000
ALL_GUILDS_WORD = "all"
NO_GUILD_WORD = "none"  # in the list of guilds: also characters without a guild
TOP_MARKER = "🏆"  # at the end of a line: the overall score is in the top 0.1% of the region


# /tournament: the only guild that uses it. Identity of a guild = region + realm + name.
@dataclass(frozen=True)
class TournamentGuild:
    region: str
    realm: str
    name: str


TOURNAMENT_GUILD = TournamentGuild(region="eu", realm="howling-fjord", name="Фортеця")

# Links shown in /help (and in the README). An empty link is not shown yet.
SOURCE_CODE_URL = "https://github.com/CemXokenc/agent-hub"
TELEGRAM_BOT_URL = ""  # TODO: https://t.me/<username> once the bot exists
DISCORD_BOT_INVITE_URL = ""  # TODO: the OAuth2 URL (scopes: bot, applications.commands)
