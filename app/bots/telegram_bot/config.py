"""Settings of the Telegram bot: the shared ones (API url), its token and the assistant."""

from pydantic import Field, SecretStr
from pydantic_settings import SettingsConfigDict

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    model_config = SettingsConfigDict(env_prefix="UAWOWRANKING_")  # UAWOWRANKING_TELEGRAM_TOKEN

    # Token: talk to @BotFather in Telegram -> /newbot (or /token for an existing bot).
    telegram_token: SecretStr

    # Free text in a private chat goes to the assistant when BOTH are set. The names have no bot
    # prefix on purpose: the service reads the same variables, so .env holds each value once.
    orchestrator_url: str | None = Field(default=None, validation_alias="ORCHESTRATOR_URL")
    assistant_secret: SecretStr | None = Field(
        default=None, validation_alias="ORCHESTRATOR_TELEGRAM_BOT_SECRET"
    )
