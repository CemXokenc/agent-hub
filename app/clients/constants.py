"""Constants of the client of our own REST API (used by the bots and by the website)."""

# A client waits this long for the API.
API_TIMEOUT_SECONDS = 10
# A turn of the assistant may try several models (30 s each) and then our API: much longer.
ORCHESTRATOR_TIMEOUT_SECONDS = 120.0

# Endpoints of the API.
GUILDS_PATH = "/guilds"
UWF_PATH = "/uwf"
RANKING_PATH = "/characters/ranking"
TOURNAMENT_PATH = "/tournament"
RAIDS_PATH = "/raids"
RAID_PROGRESS_PATH = "/raids/progress"
FOREVER_PROGRESS_PATH = "/forever/progress"

# The paths of the assistant service (app.orchestrator).
LOGIN_PATH = "/login"
LOGOUT_PATH = "/logout"
CHAT_PATH = "/chat"
BOT_CHAT_PATH = "/bot/chat"
