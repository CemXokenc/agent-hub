"""Discord glue: slash commands and messages, answered with replies.py and roles.py.

Run the API first, then: uv run python -m app.bots.discord_bot.bot
"""

import contextlib
import logging
from collections.abc import Awaitable

import discord
import httpx
from discord import app_commands

from app.bots.discord_bot.api import ApiClient, ApiError
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.pagination import Paginator, build_embed
from app.bots.discord_bot.replies import (
    ABOUT_US_URL,
    HELP_TEXT,
    RULES_URL,
    Reply,
    UwfView,
    guilds_reply,
    uwf_reply,
)
from app.bots.discord_bot.roles import RoleAnswer, role_request_answer
from app.modules.wow.game_versions import DEFAULT_VERSION

logger = logging.getLogger(__name__)

API_DOWN = "Could not get the data. Please try again later."


async def _answer(interaction: discord.Interaction, build: Awaitable[Reply]) -> None:
    # Discord waits only 3 seconds for the first answer, the API may be slower.
    await interaction.response.defer(thinking=True)
    try:
        reply = await build
    except ApiError:
        logger.exception("API request failed")
        await interaction.followup.send(API_DOWN)
        return
    if len(reply.pages) == 1:
        await interaction.followup.send(embed=build_embed(reply, 0))
        return
    view = Paginator(reply, interaction.user.id)
    view.message = await interaction.followup.send(
        embed=build_embed(reply, 0), view=view, wait=True
    )


async def _on_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
) -> None:
    """A bug must not leave the user looking at an endless "thinking..."."""
    logger.error("Command failed", exc_info=error)
    if interaction.response.is_done():
        await interaction.followup.send(API_DOWN)
    else:
        await interaction.response.send_message(API_DOWN, ephemeral=True)


class Bot(discord.Client):
    def __init__(self, settings: BotSettings) -> None:
        super().__init__(
            # message_content is privileged (enable it in the Developer Portal); it is needed
            # only to notice role requests.
            intents=discord.Intents(guilds=True, guild_messages=True, message_content=True),
            # Data shown by the bot must never ping anyone (e.g. a guild named "@everyone").
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.settings = settings
        self.http_client = httpx.AsyncClient(base_url=settings.api_url, timeout=10)
        self.api = ApiClient(self.http_client)
        self.tree = app_commands.CommandTree(self)
        self.tree.error(_on_command_error)
        _register_commands(self.tree, self.api)

    async def setup_hook(self) -> None:
        """Runs once after login: tell Discord which commands exist."""
        if self.settings.discord_guild_id is None:
            await self.tree.sync()
        else:
            server = discord.Object(id=self.settings.discord_guild_id)
            self.tree.copy_global_to(guild=server)
            await self.tree.sync(guild=server)

    async def on_ready(self) -> None:
        logger.info("Logged in as %s", self.user)

    async def on_message(self, message: discord.Message) -> None:
        author = message.author
        # Only people on a server: direct messages and other bots are ignored.
        if author.bot or not isinstance(author, discord.Member):
            return
        answer = role_request_answer(
            message.content,
            getattr(message.channel, "name", ""),
            {role.name for role in author.roles},
            author.display_name,  # the server nickname if there is one
        )
        if answer is None:
            return
        # The only ping allowed: the person who asked.
        mentions = discord.AllowedMentions(everyone=False, users=False, roles=False)
        mentions.replied_user = True
        if answer is RoleAnswer.ALREADY_MEMBER:
            await message.reply("You already have a role", allowed_mentions=mentions)
            return
        with contextlib.suppress(discord.Forbidden):  # no permission to add reactions
            await message.add_reaction("⛔")
        await message.reply(RULES_URL, allowed_mentions=mentions)

    async def close(self) -> None:
        await self.http_client.aclose()
        await super().close()


def _register_commands(tree: app_commands.CommandTree, api: ApiClient) -> None:
    @tree.command(name="guilds", description="Guilds we track")
    async def guilds(interaction: discord.Interaction) -> None:
        await _answer(interaction, guilds_reply(api))

    @tree.command(name="uwf", description="Ukrainian World First")
    @app_commands.describe(
        view="What to show (default: results)",
        expansion="Only this expansion",
        season="Only this season number",
    )
    async def uwf(
        interaction: discord.Interaction,
        view: UwfView = "results",
        expansion: app_commands.Range[str, 1, 64] | None = None,
        season: app_commands.Range[int, 1, 20] | None = None,
    ) -> None:
        await _answer(interaction, uwf_reply(api, view=view, expansion=expansion, season=season))

    @uwf.autocomplete("expansion")
    async def expansions(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        try:
            kills = await api.uwf_kills(game_version=DEFAULT_VERSION.value)
        except ApiError:
            logger.warning("No expansion suggestions: the API request failed")
            return []
        names = dict.fromkeys(kill.expansion for kill in kills)  # unique, order kept
        return [
            app_commands.Choice(name=name, value=name)
            for name in names
            if current.casefold() in name.casefold()
        ][:25]  # Discord's limit

    @tree.command(name="about_us", description="Learn more about us")
    async def about_us(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(ABOUT_US_URL)

    @tree.command(name="rules", description="Rules")
    async def rules(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(RULES_URL)

    @tree.command(name="help", description="Get information about available commands")
    async def help_command(interaction: discord.Interaction) -> None:
        reply = Reply("Available commands", (HELP_TEXT,))
        await interaction.response.send_message(embed=build_embed(reply, 0))


def main() -> None:
    settings = BotSettings()
    discord.utils.setup_logging(root=True)
    Bot(settings).run(settings.discord_token.get_secret_value(), log_handler=None)


if __name__ == "__main__":
    main()
