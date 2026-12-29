"""Settings of the orchestrator: which model to talk to.

Separate from app.core.config on purpose: the agent needs no database password.
"""

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR
from app.modules.assistant.constants import Channel
from app.orchestrator.constants import (
    BOT_SECRET_MIN_LENGTH,
    DEFAULT_LLM_BACKUP_MODEL,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MODEL,
)


class OrchestratorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        env_prefix="ORCHESTRATOR_",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,  # an error must not print a key or a secret
    )

    llm_base_url: str = Field(default=DEFAULT_LLM_BASE_URL)
    llm_model: str = Field(default=DEFAULT_LLM_MODEL)
    llm_api_key: SecretStr  # a local model accepts any non-empty value

    # Fallbacks, used only while llm_base_url is the default. Without both values: no Cloudflare.
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None
    llm_backup_model: str = Field(default=DEFAULT_LLM_BACKUP_MODEL)

    # One secret per bot: it tells the channel. Empty = that bot cannot use the service.
    telegram_bot_secret: SecretStr | None = None
    discord_bot_secret: SecretStr | None = None

    def bot_secrets(self) -> dict[Channel, SecretStr]:
        secrets = {
            Channel.TELEGRAM: self.telegram_bot_secret,
            Channel.DISCORD: self.discord_bot_secret,
        }
        return {channel: secret for channel, secret in secrets.items() if secret}

    @model_validator(mode="after")
    def check_bot_secrets(self) -> "OrchestratorSettings":
        values = [secret.get_secret_value() for secret in self.bot_secrets().values()]
        if any(len(value) < BOT_SECRET_MIN_LENGTH for value in values):
            raise ValueError(f"A bot secret needs at least {BOT_SECRET_MIN_LENGTH} characters")
        if len(set(values)) != len(values):
            raise ValueError("Every bot needs its own secret")
        return self
