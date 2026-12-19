"""Settings of the Discord bot: the shared ones (API url) plus its own token."""

from pydantic import SecretStr

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    discord_token: SecretStr
    # A Discord server id. If set, slash commands are registered on that server only and show
    # up immediately; if not, they are registered globally.
    discord_guild_id: int | None = None
