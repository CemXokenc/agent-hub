"""The settings every bot needs. The config.py of a bot adds its own token to this class.

Separate from app.core.config on purpose: a bot is a client of the REST API, so it must not
need (or even see) the database password.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR


class BaseBotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "DISCORD_GUILD_ID=" means "not set"
        extra="ignore",
    )

    api_url: str = "http://127.0.0.1:8000"
