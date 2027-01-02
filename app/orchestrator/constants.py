"""Constants of the orchestrator."""

from dataclasses import dataclass
from datetime import timedelta

# The default provider (OpenAI-compatible). Another one is a change of settings, not of code.
DEFAULT_LLM_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_LLM_MODEL = "openai/gpt-oss-120b"

# Fallbacks of the default provider, in this order: Cloudflare, then a weaker model of Groq.
CLOUDFLARE_BASE_URL = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
CLOUDFLARE_MODEL = "@cf/openai/gpt-oss-120b"
DEFAULT_LLM_BACKUP_MODEL = "openai/gpt-oss-20b"
# The third model of the chain, on the same provider and key as the first.
QWEN_MODEL = "qwen/qwen3.8-27b"
# Its free plan allows 1000 output tokens a minute and refuses a request that asks for more.
QWEN_MAX_OUTPUT_TOKENS = 512

# The error code of a model that called a tool with arguments outside the schema.
BAD_TOOL_CALL_CODE = "tool_use_failed"

# The names of the tools, as the model, the history and the website see them.
TOOL_GUILDS = "wow_guilds"
TOOL_RANK = "wow_rank"
TOOL_TOURNAMENT = "wow_tournament"
TOOL_UWF = "wow_uwf"
TOOL_CUTOFFS = "wow_cutoffs"

# Limits of one turn. The free tier counts tokens per minute, so both sides are capped.
MAX_PROMPT_CHARS = 500
MAX_OUTPUT_TOKENS = 1024  # reasoning models spend a part of it before the answer
MODEL_REQUESTS_PER_TURN = 1
LLM_TEMPERATURE = 0.0  # choosing a tool needs no creativity
LLM_TIMEOUT_SECONDS = 30.0
LLM_HTTP_RETRIES = 1  # transport-level retries of the OpenAI client (429, 5xx)

# The manual eval: a pause between phrases so that the tokens-per-minute limit is not hit.
EVAL_DELAY_SECONDS = 20.0

# Limits of a user who is not an admin: (window in seconds, messages in it).
MINUTE_LIMIT = (60, 5)
DAY_LIMIT = (24 * 60 * 60, 15)  # a sliding 24 hours, not a calendar day

# A bot starts a new conversation in a chat after this pause.
BOT_CONVERSATION_IDLE = timedelta(minutes=30)
# A shorter secret of a bot stops the start of the service.
BOT_SECRET_MIN_LENGTH = 32

# What the model sees of the conversation.
HISTORY_TURNS = 3
# Rows read to find those turns: a failed turn leaves a question without an answer.
HISTORY_MESSAGES_FETCHED = 12

# A login code is 22 characters; this only stops absurd input.
LOGIN_CODE_MAX_LENGTH = 100


# The only guild that has a tournament. Same decision as TOURNAMENT_GUILD of the bots and the
# website (a test fails when they drift).
@dataclass(frozen=True)
class TournamentGuild:
    region: str
    realm: str
    name: str


TOURNAMENT_GUILD = TournamentGuild(region="eu", realm="howling-fjord", name="Фортеця")

# Slang the model may leave untranslated -> the spec it means.
SPEC_ALIASES: dict[str, str] = dict.fromkeys(
    ("ретри", "ретрі", "ретро", "ретрик", "рпал"), "Retribution"
)
