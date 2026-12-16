"""The schedule of the worker and the limits of its jobs (machine local time)."""

# Daily jobs, as (hour, minute).
CUTOFFS_TIME = (7, 0)
GUILDS_TIME = (7, 15)
# Three passes over all characters, all of them outside the raid hours.
CHARACTERS_TIMES = ((3, 30), (9, 0), (14, 30))

# The raid hours (20:00-03:00): progress is refreshed every 20 minutes, the last time at 02:40.
RAID_HOURS = {20, 21, 22, 23, 0, 1, 2}
RAID_MINUTES = {0, 20, 40}

# A full pass of ~19k characters takes about 3.5 hours at 190 requests per 120 s.
CHARACTERS_TIMEOUT_S = 5 * 3600
JOB_TIMEOUT_S = 3600  # arq's default (300 s) is too short for a sync
