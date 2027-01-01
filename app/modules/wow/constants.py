"""Constants of the WoW module that are decisions of the code, not of the deployment."""

from app.modules.wow.regions import Region

# raider.io keeps the old page of a renamed or transferred character as "<name>-<digits>".
# A real WoW name has no digits or hyphens, so such a row is hidden (never deleted) and not synced.
RENAMED_NAME_PATTERN = "-[0-9]+$"

# Rankings (GET /characters/ranking).
# One request returns one page; `offset` reaches the rest of the list.
RANKING_DEFAULT_LIMIT = 20  # also the page size of the bots and the website
RANKING_MAX_LIMIT = 50
RANKING_MAX_OFFSET = 1_000_000  # a sanity check on input, far beyond the number of characters
RANKING_MAX_FILTER_VALUES = 50  # of one repeatable filter; there are 40 specs
RANKING_MAX_NAMES = 5  # character names (or spellings of one name) in one request
# The search by name when nobody is spelled exactly so (name_search.py).
NAME_SIMILARITY = 0.8  # difflib's ratio, 0..1
SIMILAR_NAMES_LIMIT = 5  # similar names taken for one spelling
NAME_MAX_SPELLINGS = 8  # Latin spellings tried for one Cyrillic name
# A search for similar names compares with every name; the endpoint is public, so it is bounded.
SIMILAR_MAX_SEARCHES = 6  # spellings compared in one request
SIMILAR_MAX_LENGTH = 24  # a character name has at most 12 letters; transliteration may double it

# The weekly reset of each region in UTC (weekday: Monday is 0; hour). The weekly score gain of a
# ranking is counted from it. UTC does not move with daylight saving time.
WEEKLY_RESETS: dict[Region, tuple[int, int]] = {
    Region.EU: (2, 4),  # Wednesday 04:00
    Region.US: (1, 15),  # Tuesday 15:00
}

# Tournament (GET /tournament): the lowest role score that may take part, and the list size.
TOURNAMENT_MIN_SCORE = 1000
TOURNAMENT_DEFAULT_TOP = 20
TOURNAMENT_MAX_TOP = 20

# The list endpoints: the largest page, and the usual sizes.
API_MAX_LIMIT = 200
DEFAULT_PAGE_SIZE = 50
SYNC_RUNS_DEFAULT_LIMIT = 20
RAID_PROGRESS_DEFAULT_LIMIT = 10

# Sync.
# A bulk run stops after this many failures in a row: raider.io seems to be down.
MAX_CONSECUTIVE_FAILURES = 10
CHARACTERS_BATCH_LIMIT = 500  # characters per run of the sync scripts, unless told otherwise
CHARACTER_BATCH_SIZE = 1000  # characters per INSERT (asyncpg allows 32767 parameters, 7 per row)
ERROR_TEXT_LIMIT = 500  # how much of an error text is kept in sync_runs.details

# The gap report (scripts.find_gaps). There are three passes a day, so two days without a
# successful sync is worth a look.
STALE_AFTER_DAYS = 2
GAP_EXAMPLES_LIMIT = 20  # characters printed per kind of gap

# Sync runs: what a run was for (sync_runs.kind).
SYNC_KIND_GUILDS = "guilds"
SYNC_KIND_CHARACTERS = "characters"
SYNC_KIND_CUTOFFS = "cutoffs"
SYNC_KIND_RAID_PROGRESS = "raid_progress"
SYNC_KIND_RAID_HISTORY = "raid_history"

# What a bulk run says about one item it did not refresh normally (kept in sync_runs.details).
OUTCOME_NO_LONGER_STORED = "no longer stored"
OUTCOME_PRIVATE = "private profile"
OUTCOME_MISSING = "missing on raider.io"

# The `role` filter value that means "every role", and the DPS kinds of the four-role tournament.
ROLE_ALL = "all"
CATEGORY_MELEE = "melee"
CATEGORY_RANGED = "ranged"

GUILD_NOT_FOUND_DETAIL = "Guild not found"

# UWF results (POST /uwf/kills, uwf.txt): bounds of the input.
UWF_MAX_SEASON = 20
UWF_MAX_WORLD_RANK = 1_000_000
UWF_MAX_PULLS = 100_000

# A line of an import file is `region name realm`.
CHARACTER_LINE_FIELDS = 3

# Lengths of the text columns. models.py and schemas.py use the same numbers, so a value that the
# API accepts always fits into the database. Changing one needs a migration.
GAME_VERSION_MAX_LENGTH = 16
REGION_MAX_LENGTH = 8
REALM_SLUG_MAX_LENGTH = 100
GUILD_NAME_MAX_LENGTH = 100
CHARACTER_NAME_MAX_LENGTH = 50
CLASS_NAME_MAX_LENGTH = 50
SPEC_NAME_MAX_LENGTH = 50
SEASON_SLUG_MAX_LENGTH = 64
RAID_SLUG_MAX_LENGTH = 64
RAID_DIFFICULTY_MAX_LENGTH = 8
EXPANSION_MAX_LENGTH = 64
BOSS_NAME_MAX_LENGTH = GUILD_NAME_MAX_LENGTH  # the UWF schemas use one ShortText for both
# The UWF table is narrower than guilds (64, not 100). Kept as it is: widening needs a migration.
UWF_REALM_SLUG_MAX_LENGTH = 64
PROGRESS_MAX_LENGTH = 16  # "9/9 M"
SYNC_KIND_MAX_LENGTH = 32
SYNC_STATUS_MAX_LENGTH = 16

# Numeric(precision, scale) of the scores (7, 1: up to 99999.9) and of a percent (5, 2: 100.00).
SCORE_PRECISION = 7
SCORE_SCALE = 1
PERCENT_PRECISION = 5
PERCENT_SCALE = 2

# The medals of the UWF table: 1st, 2nd and 3rd place of a season.
GOLD_MEDAL = "🥇"
SILVER_MEDAL = "🥈"
BRONZE_MEDAL = "🥉"

# The website of raider.io (the API of the integration lives under another path).
RAIDER_IO_SITE_URL = "https://raider.io"
FOREVER_RAIDER_IO_SITE_URL = "https://forever.raiderio.com"

# WoW Forever (forever.py). Guild realm = the raider.io ruleset slug.
SYNC_KIND_FOREVER_RANKS = "forever_ranks"
SYNC_KIND_FOREVER_BOSSES = "forever_bosses"
SYNC_KIND_FOREVER_LOGS = "forever_logs"
# A tier is what a season is on retail. raider.io keeps all raids of a tier under one slug.
FOREVER_FIRST_TIER = 1
FOREVER_FIRST_TIER_SLUG = "tier-forever-1"
FOREVER_RANK_DIFFICULTY = "normal"
FOREVER_REGIONS = ("eu", "us")  # tried in this order when a list does not name the region
# raider.io ruleset slug -> Warcraft Logs server slug.
FOREVER_WCL_SERVERS = {
    "pvp": "pvp",
    "normal": "normal",
    "rp": "roleplay",
    "pvp-rp": "roleplay-pvp",
}
# Warcraft Logs zones that are not raids, or repeat a whole raid as one encounter.
FOREVER_SKIPPED_ZONES = ("Dungeons", "Complete Raid")
# Column order and titles of the first raids; a new raid goes to the end, titled by its initials.
FOREVER_RAID_TITLES = {"Barrow Deeps": "BD", "Hyjal Summit": "HS", "Onyxia": "Ony"}
# The raids we know the tier of. Any other new raid waits for scripts/forever_tiers.py.
FOREVER_RAID_TIERS = {name: FOREVER_FIRST_TIER for name in FOREVER_RAID_TITLES}
# Two players log the same pull: the starts differ by less than this.
FOREVER_SAME_PULL_SECONDS = 30
# Reports are read again this far back: logs are uploaded late and grow during a raid.
FOREVER_REPORTS_OVERLAP_HOURS = 36
FOREVER_RAID_NAME_MAX_LENGTH = 100
FOREVER_RAID_TITLE_MAX_LENGTH = 16
FOREVER_PROGRESS_DEFAULT_LIMIT = 200
# A raider.io ruleset slug -> how the site and the bots name it.
FOREVER_RULESET_LABELS = {"pvp": "PvP", "normal": "PvE", "rp": "RP", "pvp-rp": "RP-PvP"}
