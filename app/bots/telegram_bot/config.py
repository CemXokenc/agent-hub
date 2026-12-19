"""Settings of the Telegram bot: the shared ones (API url) plus its own token."""

from pydantic import SecretStr

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    # Token: talk to @BotFather in Telegram -> /newbot (or /token for an existing bot).
    telegram_token: SecretStr
