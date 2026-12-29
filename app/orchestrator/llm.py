"""The model behind the agent: any server with an OpenAI-compatible API, with fallbacks."""

from typing import Any

from openai import AsyncOpenAI
from pydantic_ai import JsonSchemaTransformer
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import (
    BAD_TOOL_CALL_CODE,
    CLOUDFLARE_BASE_URL,
    CLOUDFLARE_MODEL,
    DEFAULT_LLM_BASE_URL,
    LLM_HTTP_RETRIES,
    LLM_TIMEOUT_SECONDS,
    QWEN_MAX_OUTPUT_TOKENS,
    QWEN_MODEL,
)


class FlatOptionalSchema(JsonSchemaTransformer):
    """Writes an optional argument as its plain type: `X | None` without the null branch.

    gpt-oss reads tools through the Harmony format, which renders `anyOf` poorly (the model
    ignored the descriptions and the types of our arguments). The argument stays optional,
    because it is not in `required`: the model leaves it out instead of sending null.
    """

    def transform(self, schema: dict[str, Any]) -> dict[str, Any]:
        branches = [b for b in schema.get("anyOf", []) if b != {"type": "null"}]
        if len(branches) != 1 or len(branches) == len(schema["anyOf"]):
            return schema
        rest = {key: value for key, value in schema.items() if key != "anyOf"}
        if rest.get("default") is None:
            rest.pop("default", None)
        return {**branches[0], **rest}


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
    return OpenAIChatModel(
        name,
        provider=OpenAIProvider(openai_client=client),
        profile=ModelProfile(json_schema_transformer=FlatOptionalSchema),
    )


class OutputLimit(WrapperModel):
    """A model that accepts less output than the agent asks for.

    The settings of the agent win over those of a model, so the limit is set on the request.
    """

    def __init__(self, wrapped: Model, max_tokens: int) -> None:
        super().__init__(wrapped)
        self._max_tokens = max_tokens

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        limited: ModelSettings = {**(model_settings or {}), "max_tokens": self._max_tokens}
        return await super().request(messages, limited, model_request_parameters)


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


def build_cloudflare_model(
    settings: OrchestratorSettings, name: str = CLOUDFLARE_MODEL
) -> OpenAIChatModel | None:
    """The fallback on Workers AI; None without both of its settings."""
    if not (settings.cloudflare_account_id and settings.cloudflare_api_token):
        return None
    return _openai_model(
        name,
        CLOUDFLARE_BASE_URL.format(account_id=settings.cloudflare_account_id),
        settings.cloudflare_api_token.get_secret_value(),
        retries=0,
    )


def build_model_chain(settings: OrchestratorSettings) -> Model:
    """The configured model and, for the default provider only, its fallbacks.

    Another base URL (a local model, say) gets none: its texts must not go to a cloud.
    """
    if settings.llm_base_url != DEFAULT_LLM_BASE_URL:
        return build_model(settings)

    # With a fallback at hand the next model is better than a retry of the same one.
    primary = build_model(settings, retries=0)
    fallbacks: list[Model] = []
    if cloudflare := build_cloudflare_model(settings):
        fallbacks.append(cloudflare)
    api_key = settings.llm_api_key.get_secret_value()
    qwen = _openai_model(QWEN_MODEL, settings.llm_base_url, api_key, retries=0)
    fallbacks.append(OutputLimit(qwen, QWEN_MAX_OUTPUT_TOKENS))
    fallbacks.append(
        _openai_model(settings.llm_backup_model, settings.llm_base_url, api_key, retries=0)
    )
    return FallbackModel(primary, *fallbacks, fallback_on=_should_fall_back)
