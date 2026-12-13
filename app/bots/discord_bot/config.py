"""Settings of the Discord bot.

Separate from app.core.config on purpose: the bot is a client of the REST API, so it must not
need (or even see) the database password.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR


class BotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "DISCORD_GUILD_ID=" means "not set"
        extra="ignore",
    )

    discord_token: SecretStr
    # A Discord server id. If set, slash commands are registered on that server only and show
    # up immediately; if not, they are registered globally.
    discord_guild_id: int | None = None
    api_url: str = "http://127.0.0.1:8000"
