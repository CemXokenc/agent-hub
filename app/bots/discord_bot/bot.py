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
from app.bots.discord_bot.constants import (
    ALL_GUILDS_WORD,
    API_TIMEOUT_SECONDS,
    AUTOCOMPLETE_LIMIT,
    GUILDS_DEFAULT_LIMIT,
    GUILDS_MAX_LIMIT,
    GUILDS_TEXT_MAX_LENGTH,
    NAME_OPTION_MAX_LENGTH,
    RANK_DEFAULT_MIN_SCORE,
    SPEC_OPTION_MAX_LENGTH,
    TOURNAMENT_GUILD,
    UWF_MAX_SEASON,
)
from app.bots.discord_bot.pagination import Paginator, build_embed, build_embeds
from app.bots.discord_bot.replies import (
    ABOUT_US_URL,
    HELP_TEXT,
    RULES_URL,
    RankRole,
    Reply,
    TournamentFormatChoice,
    UwfView,
    guilds_reply,
    rank_reply,
    tournament_reply,
    uwf_reply,
)
from app.bots.discord_bot.roles import RoleAnswer, role_request_answer
from app.modules.wow.constants import (
    MAX_SCORE_FILTER,
    RANKING_DEFAULT_LIMIT,
    RANKING_MAX_LIMIT,
    TOURNAMENT_DEFAULT_TOP,
    TOURNAMENT_MAX_TOP,
)
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS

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
    if reply.all_at_once:
        await interaction.followup.send(embeds=build_embeds(reply))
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
        self.http_client = httpx.AsyncClient(base_url=settings.api_url, timeout=API_TIMEOUT_SECONDS)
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


def spec_choices(class_name: str | None, current: str) -> list[app_commands.Choice[str]]:
    """Specs of the chosen class that match what is being typed (none without a class)."""
    specs = next(
        (s for name, s in CLASS_SPECS.items() if name.casefold() == (class_name or "").casefold()),
        (),
    )
    return [
        app_commands.Choice(name=spec.name, value=spec.name)
        for spec in specs
        if current.casefold() in spec.name.casefold()
    ][:AUTOCOMPLETE_LIMIT]


def _register_commands(tree: app_commands.CommandTree, api: ApiClient) -> None:
    @tree.command(name="guilds", description="Raid progress ranking of our guilds")
    @app_commands.describe(
        raid="Which raid (default: the current one)",
        limit="How many guilds to show (default: all, in pages)",
    )
    async def guilds(
        interaction: discord.Interaction,
        raid: app_commands.Range[str, 1, NAME_OPTION_MAX_LENGTH] | None = None,
        limit: app_commands.Range[int, 1, GUILDS_MAX_LIMIT] = GUILDS_DEFAULT_LIMIT,
    ) -> None:
        await _answer(interaction, guilds_reply(api, raid=raid, limit=limit))

    @guilds.autocomplete("raid")
    async def raids(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        try:
            known = await api.raids()
        except ApiError:
            logger.warning("No raid suggestions: the API request failed")
            return []
        return [
            app_commands.Choice(name=raid.name, value=raid.slug)
            for raid in reversed(known)  # the newest raid first
            if current.casefold() in raid.name.casefold()
        ][:AUTOCOMPLETE_LIMIT]

    @tree.command(name="uwf", description="Ukrainian World First")
    @app_commands.describe(
        view="What to show (default: results)",
        expansion="Only this expansion",
        season="Only this season number",
    )
    async def uwf(
        interaction: discord.Interaction,
        view: UwfView = "results",
        expansion: app_commands.Range[str, 1, NAME_OPTION_MAX_LENGTH] | None = None,
        season: app_commands.Range[int, 1, UWF_MAX_SEASON] | None = None,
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
        ][:AUTOCOMPLETE_LIMIT]

    @tree.command(name="rank", description="Mythic+ ranking of the characters we track")
    @app_commands.describe(
        top="How many players to show",
        guilds="all, or guild names separated by commas (none: characters without a guild)",
        class_name="Only this class",
        spec="Only this specialization (choose the class first)",
        role="Sort by this rating (ignored when a spec is chosen)",
        rio="Show only players with this rating or higher",
    )
    @app_commands.rename(class_name="class")
    @app_commands.choices(class_name=[app_commands.Choice(name=n, value=n) for n in CLASS_NAMES])
    async def rank(
        interaction: discord.Interaction,
        top: app_commands.Range[int, 1, RANKING_MAX_LIMIT] = RANKING_DEFAULT_LIMIT,
        guilds: app_commands.Range[str, 1, GUILDS_TEXT_MAX_LENGTH] = ALL_GUILDS_WORD,
        class_name: str | None = None,
        spec: app_commands.Range[str, 1, SPEC_OPTION_MAX_LENGTH] | None = None,
        role: RankRole = "all",
        rio: app_commands.Range[int, 0, MAX_SCORE_FILTER] = RANK_DEFAULT_MIN_SCORE,
    ) -> None:
        await _answer(
            interaction,
            rank_reply(
                api,
                top=top,
                guilds=guilds,
                class_name=class_name,
                spec=spec,
                role=role,
                min_score=rio,
            ),
        )

    @rank.autocomplete("spec")
    async def specs(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        # The option is called "class" for the user, and so it is in the namespace.
        return spec_choices(getattr(interaction.namespace, "class", None), current)

    @tree.command(name="tournament", description=f"Best players of {TOURNAMENT_GUILD.name}")
    @app_commands.describe(
        top="How many players to show in each list",
        tournament_format="How to group the players",
    )
    @app_commands.rename(tournament_format="format")
    @app_commands.choices(
        tournament_format=[
            app_commands.Choice(name="Tank / Healer / DPS", value="three_roles"),
            app_commands.Choice(name="Tank / Healer / Melee DPS / Ranged DPS", value="four_roles"),
        ]
    )
    async def tournament(
        interaction: discord.Interaction,
        top: app_commands.Range[int, 1, TOURNAMENT_MAX_TOP] = TOURNAMENT_DEFAULT_TOP,
        tournament_format: TournamentFormatChoice = "three_roles",
    ) -> None:
        await _answer(
            interaction, tournament_reply(api, top=top, tournament_format=tournament_format)
        )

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
