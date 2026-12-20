"""The settings every bot needs. The config.py of a bot adds its own token to this class.

The name of an environment variable that belongs to ONE bot starts with the name of that bot
(UAWOWRANKING_DISCORD_TOKEN), so the tokens of many bots, also on one platform, can live in one
.env. What all bots share (API_URL) has no prefix. A name without the prefix (DISCORD_TOKEN) is
NOT read: a variable left over from another bot must not be taken by mistake.

A bot is a client of the REST API: it must not need (or even see) the database password, so it
builds on app.clients.config and not on app.core.config.
"""

from app.clients.config import BaseClientSettings


class BaseBotSettings(BaseClientSettings):
    """Settings of a bot: for now exactly what any client of the API has."""
