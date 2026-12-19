"""Settings of the Discord bot: the shared ones (API url) plus its own token."""

from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    model_config = SettingsConfigDict(env_prefix="UAWOWRANKING_")  # UAWOWRANKING_DISCORD_TOKEN

    discord_token: SecretStr
    # A Discord server id. If set, slash commands are registered on that server only and show
    # up immediately; if not, they are registered globally.
    discord_guild_id: int | None = None
