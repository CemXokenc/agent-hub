"""The setting every client of the REST API needs: where the API is.

A client (a bot, the website) is separate from app.core.config on purpose: it talks to the API
over HTTP, so it must not need (or even see) the database password.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR


class BaseClientSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "UAWOWRANKING_DISCORD_GUILD_ID=" means "not set"
        extra="ignore",
    )

    # An alias is read as it is, without the prefix of a bot.
    api_url: str = Field(default="http://127.0.0.1:8000", validation_alias="API_URL")
