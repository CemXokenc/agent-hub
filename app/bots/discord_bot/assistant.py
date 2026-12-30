"""Free text -> the assistant: direct messages, and @mentions of members with a listed role."""

import logging
from collections.abc import Collection
from dataclasses import dataclass
from http import HTTPStatus

import discord
from pydantic import SecretStr

from app.bots.discord_bot.answers import build_reply
from app.bots.discord_bot.pagination import Paginator, build_embed, build_embeds
from app.bots.discord_bot.replies import ASSISTANT_NOTICE, Reply
from app.clients.orchestrator import OrchestratorClient, OrchestratorError
from app.modules.auth.constants import DISPLAY_NAME_MAX_LENGTH
from app.orchestrator.constants import MAX_PROMPT_CHARS

logger = logging.getLogger(__name__)

ASSISTANT_DOWN = "The assistant is unavailable right now. Commands still work, see /help."
ANSWER_FAILED = "Could not answer. Please try again later."
TOO_LONG = f"The message is too long: at most {MAX_PROMPT_CHARS} characters."
ROLE_REQUIRED = "On this server I answer only members with certain roles. Send me a direct message."
EMPTY_QUESTION = "Write your question in the same message, after the mention."

# Answers of the service whose sentence is written for the user. Others (a wrong secret, a
# request it cannot read) are our own fault.
_STATUSES_FOR_THE_USER = frozenset(
    {
        HTTPStatus.FORBIDDEN,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    }
)


@dataclass(frozen=True)
class Assistant:
    """Where free text goes: the service and the secret of this bot."""

    client: OrchestratorClient
    secret: SecretStr


async def answer_mention(
    message: discord.Message,
    author: discord.Member,
    assistant: Assistant,
    *,
    bot_id: int,
    role_ids: Collection[int],
) -> None:
    """A server message. Only an @mention written in the text counts, not the ping of a reply."""
    # No listed roles: the assistant is off on servers, the bot stays silent.
    if not role_ids or bot_id not in message.raw_mentions:
        return
    if not any(role.id in role_ids for role in author.roles):
        await message.reply(ROLE_REQUIRED, mention_author=False)
        return
    text = message.content.replace(f"<@{bot_id}>", "").replace(f"<@!{bot_id}>", "")
    if not text.strip():
        await message.reply(EMPTY_QUESTION, mention_author=False)
        return
    await ask_assistant(message, assistant, text)


async def ask_assistant(message: discord.Message, assistant: Assistant, text: str) -> None:
    text = text.strip()
    if not text:  # a sticker or a file without words
        return
    if len(text) > MAX_PROMPT_CHARS:
        await message.reply(TOO_LONG, mention_author=False)
        return
    try:
        async with message.channel.typing():
            response = await assistant.client.bot_chat(
                assistant.secret.get_secret_value(),
                text,
                external_user_id=str(message.author.id),
                chat_id=str(message.channel.id),
                display_name=message.author.display_name[:DISPLAY_NAME_MAX_LENGTH],
            )
        await _send(message, build_reply(response))
        if response.show_notice:
            await message.channel.send(ASSISTANT_NOTICE)
    except OrchestratorError as error:
        if error.status_code in _STATUSES_FOR_THE_USER and error.detail:
            await message.reply(error.detail, mention_author=False)
            return
        logger.error("The assistant failed: %s", error)
        await message.reply(ASSISTANT_DOWN, mention_author=False)
    except Exception:
        # A bug must not leave the user without any answer.
        logger.exception("Could not answer a message")
        await message.reply(ANSWER_FAILED, mention_author=False)


async def _send(message: discord.Message, reply: Reply) -> None:
    if reply.all_at_once:
        await message.reply(embeds=build_embeds(reply), mention_author=False)
        return
    if reply.page_count == 1:
        await message.reply(embed=build_embed(reply, 0), mention_author=False)
        return
    view = Paginator(reply, message.author.id)
    view.message = await message.reply(embed=build_embed(reply, 0), view=view, mention_author=False)
