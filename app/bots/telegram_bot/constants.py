"""Constants of the Telegram bot that are decisions of the code, not of the deployment.

Deployment settings (token, API url) live in config.py, what both bots share in
app/bots/common/constants.py. Limits of Telegram itself are marked.
"""

from app.bots.common.constants import GUILDS_MAX_LIMIT

# Telegram: a text message holds at most 4096 characters (counted after the markup is parsed, so
# counting the HTML tags as well is safe).
MAX_MESSAGE_LENGTH = 4096

# A page of a long list: at most this many lines (a page also has to fit one message).
MAX_LINES = 20

# The "first" and "last" page buttons appear from this number of pages.
FIRST_LAST_MIN_PAGES = 4

# The page buttons work this long after the last click; at most this many replies are kept.
REPLY_TTL_SECONDS = 300
MAX_STORED_REPLIES = 500

# Room kept for the "... and N more" note at the end of a season that had to be cut.
MORE_NOTE_RESERVE = 20

# /uwf with an expansion: one message per season. More seasons than this fall back to pages.
MAX_SEPARATE_MESSAGES = 5

# Limits of the text options of the commands.
NAME_OPTION_MAX_LENGTH = 64  # an expansion or a raid
SPEC_OPTION_MAX_LENGTH = 50
GUILDS_TEXT_MAX_LENGTH = 200

# /guilds
GUILDS_DEFAULT_LIMIT = GUILDS_MAX_LIMIT  # everybody, in pages

# The command menu of Telegram (the "/" button): command -> description.
BOT_COMMANDS = (
    ("guilds", "Raid progress ranking of our guilds"),
    ("rank", "Mythic+ ranking of the characters we track"),
    ("tournament", "Best players of the tournament guild"),
    ("uwf", "Ukrainian World First"),
    ("help", "Available commands"),
)

# Buttons under a long answer.
FIRST_LABEL = "⏮"
PREVIOUS_LABEL = "◀"
NEXT_LABEL = "▶"
LAST_LABEL = "⏭"
