"""Settings of the bots: the variables of one bot start with its name, API_URL is shared."""

import pytest
from pydantic import ValidationError

from app.bots.discord_bot.config import BotSettings as DiscordSettings
from app.bots.telegram_bot.config import BotSettings as TelegramSettings

PREFIXED = (
    "UAWOWRANKING_DISCORD_TOKEN",
    "UAWOWRANKING_DISCORD_GUILD_ID",
    "UAWOWRANKING_TELEGRAM_TOKEN",
    "UAWOWRANKING_API_URL",
    "API_URL",
)
UNPREFIXED = ("DISCORD_TOKEN", "DISCORD_GUILD_ID", "TELEGRAM_TOKEN")


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The machine of a developer may have some of these set."""
    for name in (*PREFIXED, *UNPREFIXED):
        monkeypatch.delenv(name, raising=False)


def test_each_bot_reads_the_variables_with_its_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UAWOWRANKING_DISCORD_TOKEN", "discord-secret")
    monkeypatch.setenv("UAWOWRANKING_DISCORD_GUILD_ID", "77")
    monkeypatch.setenv("UAWOWRANKING_TELEGRAM_TOKEN", "123456:telegram-secret")

    discord = DiscordSettings(_env_file=None)
    telegram = TelegramSettings(_env_file=None)

    assert discord.discord_token.get_secret_value() == "discord-secret"
    assert discord.discord_guild_id == 77
    assert telegram.telegram_token.get_secret_value() == "123456:telegram-secret"


def test_an_empty_guild_id_means_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UAWOWRANKING_DISCORD_TOKEN", "x")
    monkeypatch.setenv("UAWOWRANKING_DISCORD_GUILD_ID", "")

    assert DiscordSettings(_env_file=None).discord_guild_id is None


def test_a_token_without_the_prefix_is_not_taken(monkeypatch: pytest.MonkeyPatch) -> None:
    """A variable left over from another bot must not start this one with a wrong token."""
    monkeypatch.setenv("DISCORD_TOKEN", "old")
    monkeypatch.setenv("TELEGRAM_TOKEN", "old")

    with pytest.raises(ValidationError, match="discord_token"):
        DiscordSettings(_env_file=None)
    with pytest.raises(ValidationError, match="telegram_token"):
        TelegramSettings(_env_file=None)


def test_the_api_url_is_shared_and_has_no_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UAWOWRANKING_DISCORD_TOKEN", "x")
    monkeypatch.setenv("UAWOWRANKING_TELEGRAM_TOKEN", "1:x")
    assert DiscordSettings(_env_file=None).api_url == "http://127.0.0.1:8000"

    monkeypatch.setenv("UAWOWRANKING_API_URL", "http://ignored")
    monkeypatch.setenv("API_URL", "http://api:8000")

    assert DiscordSettings(_env_file=None).api_url == "http://api:8000"
    assert TelegramSettings(_env_file=None).api_url == "http://api:8000"
