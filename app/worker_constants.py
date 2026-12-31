"""The schedule of the worker, the limits of its jobs (machine local time) and its names."""

from typing import Final

# Daily jobs, as (hour, minute).
CUTOFFS_TIME = (7, 0)
GUILDS_TIME = (7, 15)
# Three passes over all characters, all of them outside the raid hours.
CHARACTERS_TIMES = ((3, 30), (9, 0), (14, 30))
# Weekly audit of the assistant: between the rosters and the 09:00 pass.
AUDIT_WEEKDAY: Final = "mon"
AUDIT_TIME = (8, 0)

# The raid hours (20:00-03:00): progress is refreshed every 20 minutes, the last time at 02:40.
RAID_HOURS = {20, 21, 22, 23, 0, 1, 2}
RAID_MINUTES = {0, 20, 40}

# WoW Forever: ranks and logs, between the other jobs. Once a week all reports are read again.
FOREVER_HOURS = {2, 13, 18, 23}
FOREVER_MINUTE = 50
FOREVER_RESET_WEEKDAY: Final = "sun"
FOREVER_RESET_TIME = (12, 45)

# A full pass of ~19k characters takes about 3.5 hours at 190 requests per 120 s.
CHARACTERS_TIMEOUT_S = 5 * 3600
JOB_TIMEOUT_S = 3600  # arq's default (300 s) is too short for a sync

# The ids of the scheduled jobs (also arq's lock names, see startup()).
GUILDS_JOB_ID = "sync_guilds"
CHARACTERS_JOB_ID = "sync_characters"
CUTOFFS_JOB_ID = "sync_cutoffs"
RAID_PROGRESS_JOB_ID = "sync_raid_progress"
AUDIT_JOB_ID = "weekly_audit"
FOREVER_JOB_ID = "sync_forever"
FOREVER_RESET_JOB_ID = "reset_forever_logs"

# The keys of the context that arq passes to every job.
CTX_SESSIONS = "sessions"
CTX_CLIENT = "client"

LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
