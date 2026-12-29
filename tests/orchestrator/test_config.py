import pytest
from pydantic import SecretStr, ValidationError

from app.modules.assistant.constants import Channel
from app.orchestrator.config import OrchestratorSettings


def make(telegram: str | None, discord: str | None) -> OrchestratorSettings:
    return OrchestratorSettings(
        _env_file=None,
        llm_api_key=SecretStr("key"),
        telegram_bot_secret=SecretStr(telegram) if telegram else None,
        discord_bot_secret=SecretStr(discord) if discord else None,
    )


def test_a_bot_without_a_secret_is_off() -> None:
    assert list(make("a" * 32, None).bot_secrets()) == [Channel.TELEGRAM]


@pytest.mark.parametrize(("telegram", "discord"), [("short", None), ("a" * 32, "a" * 32)])
def test_weak_secrets_stop_the_start_without_printing_them(
    telegram: str, discord: str | None
) -> None:
    with pytest.raises(ValidationError) as error:
        make(telegram, discord)

    assert telegram not in str(error.value)
