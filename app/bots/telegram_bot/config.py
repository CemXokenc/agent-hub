"""Settings of the Telegram bot: the shared ones (API url) plus its own token."""

from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    model_config = SettingsConfigDict(env_prefix="UAWOWRANKING_")  # UAWOWRANKING_TELEGRAM_TOKEN

    # Token: talk to @BotFather in Telegram -> /newbot (or /token for an existing bot).
    telegram_token: SecretStr
