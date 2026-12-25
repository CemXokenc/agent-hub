"""Settings of the orchestrator: which model to talk to.

Separate from app.core.config on purpose: the agent needs no database password.
"""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import BASE_DIR
from app.orchestrator.constants import (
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
    )

    llm_base_url: str = Field(default=DEFAULT_LLM_BASE_URL)
    llm_model: str = Field(default=DEFAULT_LLM_MODEL)
    llm_api_key: SecretStr  # a local model accepts any non-empty value

    # Fallbacks, used only while llm_base_url is the default. Without both values: no Cloudflare.
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None
    llm_backup_model: str = Field(default=DEFAULT_LLM_BACKUP_MODEL)
