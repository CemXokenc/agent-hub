"""Settings of the Discord bot: the shared ones (API url), its token and the assistant."""

from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import NoDecode, SettingsConfigDict

from app.bots.common.config import BaseBotSettings


class BotSettings(BaseBotSettings):
    model_config = SettingsConfigDict(env_prefix="UAWOWRANKING_")  # UAWOWRANKING_DISCORD_TOKEN

    discord_token: SecretStr
    # A Discord server id. If set, slash commands are registered on that server only and show
    # up immediately; if not, they are registered globally.
    discord_guild_id: int | None = None

    # Free text (DMs and @mentions) goes to the assistant when BOTH are set. The names have no bot
    # prefix on purpose: the service reads the same variables, so .env holds each value once.
    orchestrator_url: str | None = Field(default=None, validation_alias="ORCHESTRATOR_URL")
    assistant_secret: SecretStr | None = Field(
        default=None, validation_alias="ORCHESTRATOR_DISCORD_BOT_SECRET"
    )
    # UAWOWRANKING_DISCORD_ASSISTANT_ROLE_IDS: role ids with commas. On a server only members
    # with one of them may ask by @mention; empty = nobody (direct messages are not limited).
    discord_assistant_role_ids: Annotated[frozenset[int], NoDecode] = frozenset()

    @field_validator("discord_assistant_role_ids", mode="before")
    @classmethod
    def split_role_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(int(part) for part in value.split(",") if part.strip())
        return value
