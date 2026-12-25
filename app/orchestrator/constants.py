"""Constants of the orchestrator."""

# The default provider (OpenAI-compatible). Another one is a change of settings, not of code.
DEFAULT_LLM_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_LLM_MODEL = "openai/gpt-oss-120b"

# Limits of one turn. The free tier counts tokens per minute, so both sides are capped.
MAX_PROMPT_CHARS = 500
MAX_OUTPUT_TOKENS = 1024  # reasoning models spend a part of it before the answer
MODEL_REQUESTS_PER_TURN = 1
LLM_TEMPERATURE = 0.0  # choosing a tool needs no creativity
LLM_TIMEOUT_SECONDS = 30.0
LLM_HTTP_RETRIES = 1  # transport-level retries of the OpenAI client (429, 5xx)

# The manual eval: a pause between phrases so that the tokens-per-minute limit is not hit.
EVAL_DELAY_SECONDS = 12.0
