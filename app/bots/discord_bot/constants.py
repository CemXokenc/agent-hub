"""Constants of the Discord bot that are decisions of the code, not of the deployment.

Deployment settings (token, API url) live in config.py, what both bots share in
app/bots/common/constants.py. Limits of Discord itself are marked.
"""

# Discord: an embed description holds at most 4096 characters, all embeds of ONE message together
# at most 6000 characters and 10 embeds.
MAX_DESCRIPTION = 4096
EMBED_TOTAL_LIMIT = 6000
MAX_EMBEDS = 10

# A page of a long list: at most this many lines (a page also has to fit MAX_DESCRIPTION).
MAX_LINES = 20

# The page buttons stop working after this long without a click.
PAGINATOR_TIMEOUT_SECONDS = 300

# Limits of the text options of the commands.
NAME_OPTION_MAX_LENGTH = 64  # an expansion or a raid
SPEC_OPTION_MAX_LENGTH = 50

# The link the bot answers a wrong role request with.
RULES_URL = (
    "https://cdn.discordapp.com/attachments/786720808788688918/1202356554523742289/image.png"
    "?ex=65e8d84d&is=65d6634d&hm=dee787e24cb77005a58568556547af37a24fe98bfcb11c1f6ecabc1bf72842ff&"
)

# The role request: the WHOLE message members post (in Ukrainian) in the flood channel, and the
# roles involved. "@Counselor" is how the mention is shown to people (message.clean_content).
ROLE_REQUEST_TEXT = (
    "Слава Україні! Усі умови мною виконані, із правилами погоджуюся! "
    "Будь ласка @Counselor , видайте мені роль члена гільдії!🙂"
)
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
# Discord: the name and the value of one suggestion hold at most this many characters.
CHOICE_MAX_LENGTH = 100

# /rank
GUILDS_TEXT_MAX_LENGTH = 200
# How long the guild list of the autocomplete is kept (the progress changes every 20 minutes
# at most).
GUILD_OPTIONS_TTL_SECONDS = 300

# Discord: an embed title holds at most 256 characters, a footer 2048.
MAX_TITLE = 256

# Shown when the API does not answer (a command or a page button).
API_DOWN = "Could not get the data. Please try again later."
