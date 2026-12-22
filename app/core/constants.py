"""Constants of the public access to the API (through Caddy, see deploy/Caddyfile)."""

# Caddy sets this header on every request it forwards. A request without it comes from inside
# the Docker network (the bots, the website, the healthcheck) and is not restricted.
PROXY_CLIENT_HEADER = "x-forwarded-for"

# The path under which Caddy serves the API. Caddy strips it before forwarding.
PUBLIC_API_PREFIX = "/api"

PUBLIC_METHODS = frozenset({"GET", "HEAD"})
# Diagnostics: never served to the internet.
PRIVATE_PATH_PREFIXES = ("/sync-runs",)

PUBLIC_RATE_LIMIT = 60  # requests of one address per window
PUBLIC_RATE_WINDOW_SECONDS = 60
PUBLIC_RATE_MAX_CLIENTS = 4096  # addresses kept in memory; the least recently seen is dropped
