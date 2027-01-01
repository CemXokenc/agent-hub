"""Constants shared by the bots: decisions about the data and the project links.

Limits and decisions of one platform live in that bot's own constants.py.
"""

from dataclasses import dataclass

# The age of an update in words: "12 min ago", "3 h ago", "2 d ago".
MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR

# /guilds
GUILDS_MAX_LIMIT = 200  # what the API gives at most

ALL_GUILDS_WORD = "all"
NO_GUILD_WORD = "none"  # in the list of guilds: also characters without a guild
TOP_MARKER = "🏆"  # at the end of a line: the overall score is in the top 0.1% of the region
SILVER_MARKER = "🎖️"  # the same for the top 1%; shown only without TOP_MARKER

# /guilds version=forever
FOREVER_GUILDS_TITLE = "Guilds · WoW Forever"
FOREVER_NO_GUILDS = "No WoW Forever guilds yet."
FOREVER_NO_RAID_OPTION = "WoW Forever has one table per tier: leave out `raid`, use `tier`."
FOREVER_ONLY_TIER_OPTION = "`tier` is for WoW Forever: add `version=forever`."
FOREVER_MAX_TIER_OPTION = 100  # only a bound of the option; the API knows the real tiers
FOREVER_INCOMPLETE_PULLS_NOTE = "* some killed bosses have no pull data"


# /tournament: the only guild that uses it. Identity of a guild = region + realm + name.
@dataclass(frozen=True)
class TournamentGuild:
    region: str
    realm: str
    name: str


TOURNAMENT_GUILD = TournamentGuild(region="eu", realm="howling-fjord", name="Фортеця")

# The guild that runs the project, named in /help.
POWERED_BY = "Нехай Щастить"

# Links shown in /help (and in the README). An empty link is not shown.
SITE_URL = "https://agent-hub-ua.duckdns.org"
SOURCE_CODE_URL = "https://github.com/CemXokenc/agent-hub"
TELEGRAM_BOT_URL = "https://t.me/uawowranking_bot"

# The invite link of the Discord bot. The application is the one of the production bot (the old
# bot's application: its token will run this code). "Public Bot" must be on in the Developer
# Portal (Bot tab) so that other people can add it.
DISCORD_APPLICATION_ID = 1171424011897544704
# View channels + send messages + embed links + add reactions + read message history.
DISCORD_BOT_PERMISSIONS = 85056
DISCORD_BOT_INVITE_URL = (
    f"https://discord.com/oauth2/authorize?client_id={DISCORD_APPLICATION_ID}"
    f"&scope=bot+applications.commands&permissions={DISCORD_BOT_PERMISSIONS}"
)
