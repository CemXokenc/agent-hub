"""The settings every bot needs. The config.py of a bot adds its own token to this class.

The name of an environment variable that belongs to ONE bot starts with the name of that bot
(UAWOWRANKING_DISCORD_TOKEN), so the tokens of many bots, also on one platform, can live in one
.env. What all bots share (API_URL) has no prefix. A name without the prefix (DISCORD_TOKEN) is
NOT read: a variable left over from another bot must not be taken by mistake.

Separate from app.core.config on purpose: a bot is a client of the REST API, so it must not
need (or even see) the database password.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR


class BaseBotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "UAWOWRANKING_DISCORD_GUILD_ID=" means "not set"
        extra="ignore",
    )

    # An alias is read as it is, without the prefix of a bot.
    api_url: str = Field(default="http://127.0.0.1:8000", validation_alias="API_URL")
