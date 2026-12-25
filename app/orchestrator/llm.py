"""The model behind the agent: any server with an OpenAI-compatible API."""

from openai import AsyncOpenAI
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.orchestrator.config import OrchestratorSettings
from app.orchestrator.constants import LLM_HTTP_RETRIES, LLM_TIMEOUT_SECONDS


def build_model(settings: OrchestratorSettings) -> OpenAIChatModel:
    client = AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key.get_secret_value(),
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=LLM_HTTP_RETRIES,
    )
    return OpenAIChatModel(settings.llm_model, provider=OpenAIProvider(openai_client=client))
