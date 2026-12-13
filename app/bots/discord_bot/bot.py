"""Discord glue: slash commands that call replies.py and send the result.

Run the API first, then: uv run python -m app.bots.discord_bot.bot
"""

import logging
from collections.abc import Awaitable

import discord
import httpx
from discord import app_commands

from app.bots.discord_bot.api import ApiClient, ApiError
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.replies import HELP_TEXT, Reply, guilds_reply, uwf_reply

logger = logging.getLogger(__name__)

API_DOWN = "Не вдалося отримати дані. Спробуйте трохи пізніше."


def _embed(reply: Reply) -> discord.Embed:
    embed = discord.Embed(title=reply.title, description=reply.description)
    if reply.footer:
        embed.set_footer(text=reply.footer)
    return embed


async def _answer(interaction: discord.Interaction, build: Awaitable[Reply]) -> None:
    # Discord waits only 3 seconds for the first answer, the API may be slower.
    await interaction.response.defer(thinking=True)
    try:
        reply = await build
    except ApiError:
        logger.exception("API request failed")
        await interaction.followup.send(API_DOWN)
        return
    await interaction.followup.send(embed=_embed(reply))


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
            # Slash commands need no privileged intents: the bot never reads messages.
            intents=discord.Intents(guilds=True),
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

    async def close(self) -> None:
        await self.http_client.aclose()
        await super().close()


def _register_commands(tree: app_commands.CommandTree, api: ApiClient) -> None:
    @tree.command(name="guilds", description="Гільдії, які ми відстежуємо")
    @app_commands.describe(page="Номер сторінки")
    async def guilds(
        interaction: discord.Interaction, page: app_commands.Range[int, 1] = 1
    ) -> None:
        await _answer(interaction, guilds_reply(api, page=page))

    @tree.command(name="uwf", description="Ukrainian World First")
    @app_commands.describe(
        season="Номер сезону", expansion="Доповнення, напр. Midnight", page="Номер сторінки"
    )
    async def uwf(
        interaction: discord.Interaction,
        season: app_commands.Range[int, 1, 20] | None = None,
        expansion: app_commands.Range[str, 1, 64] | None = None,
        page: app_commands.Range[int, 1] = 1,
    ) -> None:
        await _answer(interaction, uwf_reply(api, season=season, expansion=expansion, page=page))

    @tree.command(name="help", description="Список команд")
    async def help_command(interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=_embed(Reply("Команди", HELP_TEXT)), ephemeral=True
        )


def main() -> None:
    settings = BotSettings()
    discord.utils.setup_logging(root=True)
    Bot(settings).run(settings.discord_token.get_secret_value(), log_handler=None)


if __name__ == "__main__":
    main()
