"""The model behind the agent: any server with an OpenAI-compatible API, with fallbacks."""

from openai import AsyncOpenAI
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import (
    BAD_TOOL_CALL_CODE,
    CLOUDFLARE_BASE_URL,
    CLOUDFLARE_MODEL,
    DEFAULT_LLM_BASE_URL,
    LLM_HTTP_RETRIES,
    LLM_TIMEOUT_SECONDS,
)


def _openai_model(
    name: str,
    base_url: str,
    api_key: str,
    *,
    retries: int,
) -> OpenAIChatModel:
    client = AsyncOpenAI(
        base_url=base_url,
        api_key=api_key,
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=retries,
    )
    return OpenAIChatModel(name, provider=OpenAIProvider(openai_client=client))


def build_model(
    settings: OrchestratorSettings,
    *,
    retries: int = LLM_HTTP_RETRIES,
) -> OpenAIChatModel:
    """The configured model alone (what the eval measures)."""
    return _openai_model(
        settings.llm_model,
        settings.llm_base_url,
        settings.llm_api_key.get_secret_value(),
        retries=retries,
    )


def is_bad_tool_call(error: Exception) -> bool:
    """The model's own mistake, rejected by the provider: not an outage."""
    return (
        isinstance(error, ModelHTTPError)
        and isinstance(error.body, dict)
        and error.body.get("code") == BAD_TOOL_CALL_CODE
    )


def _should_fall_back(error: Exception) -> bool:
    return isinstance(error, ModelAPIError) and not is_bad_tool_call(error)


def build_model_chain(settings: OrchestratorSettings) -> Model:
    """The configured model and, for the default provider only, its fallbacks.

    Another base URL (a local model, say) gets none: its texts must not go to a cloud.
    """
    if settings.llm_base_url != DEFAULT_LLM_BASE_URL:
        return build_model(settings)

    # With a fallback at hand the next model is better than a retry of the same one.
    primary = build_model(settings, retries=0)
    fallbacks: list[Model] = []
    if settings.cloudflare_account_id and settings.cloudflare_api_token:
        fallbacks.append(
            _openai_model(
                CLOUDFLARE_MODEL,
                CLOUDFLARE_BASE_URL.format(account_id=settings.cloudflare_account_id),
                settings.cloudflare_api_token.get_secret_value(),
                retries=0,
            )
        )
    fallbacks.append(
        _openai_model(
            settings.llm_backup_model,
            settings.llm_base_url,
            settings.llm_api_key.get_secret_value(),
            retries=0,
        )
    )
    return FallbackModel(primary, *fallbacks, fallback_on=_should_fall_back)
