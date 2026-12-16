"""Numbers of the WoW module that are decisions of the code, not of the deployment."""

# Rankings (GET /characters/ranking).
RANKING_DEFAULT_LIMIT = 10
RANKING_MAX_LIMIT = 50
# Upper bound of the `min_score` filter; a sanity check on input, not a raider.io rule.
MAX_SCORE_FILTER = 5000

# Tournament (GET /tournament): the lowest role score that may take part, and the list size.
TOURNAMENT_MIN_SCORE = 1000
TOURNAMENT_DEFAULT_TOP = 15
# Four lists of this size must fit into one Discord message (6000 characters).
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
