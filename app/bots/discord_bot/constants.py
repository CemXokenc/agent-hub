"""Constants of the Discord bot that are decisions of the code, not of the deployment.

Deployment settings (token, API url) live in config.py. Limits of Discord itself are marked.
"""

from dataclasses import dataclass

# Discord: an embed description holds at most 4096 characters, all embeds of ONE message together
# at most 6000 characters and 10 embeds.
MAX_DESCRIPTION = 4096
EMBED_TOTAL_LIMIT = 6000
MAX_EMBEDS = 10

# A page of a long list: at most this many lines (a page also has to fit MAX_DESCRIPTION).
MAX_LINES = 20

# The page buttons stop working after this long without a click.
PAGINATOR_TIMEOUT_SECONDS = 300

# The bot waits this long for the API.
API_TIMEOUT_SECONDS = 10

# Limits of the text options of the commands.
NAME_OPTION_MAX_LENGTH = 64  # an expansion or a raid
SPEC_OPTION_MAX_LENGTH = 50

# The age of an update in words: "12 min ago", "3 h ago", "2 d ago".
MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR

# Endpoints of the API the bot talks to.
UWF_PATH = "/uwf"
RANKING_PATH = "/characters/ranking"
TOURNAMENT_PATH = "/tournament"
RAIDS_PATH = "/raids"
RAID_PROGRESS_PATH = "/raids/progress"

# Links the bot answers with.
ABOUT_US_URL = "https://youtu.be/xvpVTd1gt5Q"
RULES_URL = (
    "https://cdn.discordapp.com/attachments/786720808788688918/1202356554523742289/image.png"
    "?ex=65e8d84d&is=65d6634d&hm=dee787e24cb77005a58568556547af37a24fe98bfcb11c1f6ecabc1bf72842ff&"
)
SOURCE_URL = "https://github.com/CemXokenc/uawowguilds"

# The role request: what members type (in Ukrainian) in the flood channel, and the roles involved.
TRIGGER = "видайте мені роль члена гільдії"
CHANNEL_MARKER = "флудилка"
GUEST_ROLE = "Guest"
MEMBER_ROLE = "guild member"

# Room kept for the "... and N more" note at the end of a season that had to be cut.
MORE_NOTE_RESERVE = 20

# /uwf with an expansion: the number of non-breaking spaces in the invisible last line of every
# embed, so that all of them are equally wide. The font is proportional: tune it by eye.
UWF_PAD_WIDTH = 120

# The "first" and "last" page buttons appear from this number of pages.
FIRST_LAST_MIN_PAGES = 4

# Discord: at most this many suggestions of an autocomplete.
AUTOCOMPLETE_LIMIT = 25

# /guilds
GUILDS_MAX_LIMIT = 200  # what the API gives at most
GUILDS_DEFAULT_LIMIT = GUILDS_MAX_LIMIT  # everybody, in pages

# /rank
RANK_DEFAULT_MIN_SCORE = 2000
ALL_GUILDS_WORD = "all"
NO_GUILD_WORD = "none"  # in the list of guilds: also characters without a guild
GUILDS_TEXT_MAX_LENGTH = 200
TOP_MARKER = "🏆"  # at the end of a line: the overall score is in the top 0.1% of the region


# /tournament: the only guild that uses it. Identity of a guild = region + realm + name.
@dataclass(frozen=True)
class TournamentGuild:
    region: str
    realm: str
    name: str


TOURNAMENT_GUILD = TournamentGuild(region="eu", realm="howling-fjord", name="Фортеця")
