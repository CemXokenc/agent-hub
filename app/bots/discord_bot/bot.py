"""Discord glue: slash commands and messages, answered with replies.py and roles.py.

Run the API first, then: uv run python -m app.bots.discord_bot.bot
"""

import contextlib
import logging
from collections.abc import Awaitable

import discord
import httpx
from discord import app_commands

from app.bots.common.constants import (
    ALL_GUILDS_WORD,
    FOREVER_MAX_TIER_OPTION,
    GUILDS_MAX_LIMIT,
    TOURNAMENT_GUILD,
)
from app.bots.discord_bot.assistant import Assistant, answer_mention, ask_assistant
from app.bots.discord_bot.config import BotSettings
from app.bots.discord_bot.constants import (
    API_DOWN,
    AUTOCOMPLETE_LIMIT,
    GUILDS_TEXT_MAX_LENGTH,
    NAME_OPTION_MAX_LENGTH,
    RULES_URL,
    SPEC_OPTION_MAX_LENGTH,
)
from app.bots.discord_bot.guild_suggestions import GuildOptionsCache, guild_suggestions
from app.bots.discord_bot.pagination import Paginator, build_embed, build_embeds
from app.bots.discord_bot.replies import (
    ASSISTANT_HELP,
    HELP_TEXT,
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
from app.clients.api import ApiClient, ApiError
from app.clients.constants import API_TIMEOUT_SECONDS, ORCHESTRATOR_TIMEOUT_SECONDS
from app.clients.orchestrator import OrchestratorClient
from app.modules.wow.constants import (
    UWF_MAX_SEASON,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, GameVersion
from app.modules.wow.specs import CLASS_NAMES, CLASS_SPECS

logger = logging.getLogger(__name__)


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
    if reply.page_count == 1:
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
            # to notice role requests.
            intents=discord.Intents(
                guilds=True, guild_messages=True, dm_messages=True, message_content=True
            ),
            # Data shown by the bot must never ping anyone (e.g. a guild named "@everyone").
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.settings = settings
        self.http_client = httpx.AsyncClient(base_url=settings.api_url, timeout=API_TIMEOUT_SECONDS)
        self.api = ApiClient(self.http_client)
        self.assistant: Assistant | None = None
        self.assistant_http: httpx.AsyncClient | None = None
        if settings.orchestrator_url and settings.assistant_secret:
            self.assistant_http = httpx.AsyncClient(
                base_url=settings.orchestrator_url, timeout=ORCHESTRATOR_TIMEOUT_SECONDS
            )
            self.assistant = Assistant(
                OrchestratorClient(self.assistant_http), settings.assistant_secret
            )
        self.tree = app_commands.CommandTree(self)
        self.tree.error(_on_command_error)
        help_text = HELP_TEXT if self.assistant is None else f"{HELP_TEXT}\n\n{ASSISTANT_HELP}"
        _register_commands(self.tree, self.api, help_text)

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
        # Other bots and system messages (a pin, a join) are ignored.
        if author.bot or message.type not in (
            discord.MessageType.default,
            discord.MessageType.reply,
        ):
            return
        if message.guild is None:  # a direct message
            if self.assistant is not None:
                await ask_assistant(message, self.assistant, message.content)
            return
        if not isinstance(author, discord.Member):
            return
        answer = role_request_answer(
            message.clean_content,  # a mention reads "@Name", not "<@&123>"
            getattr(message.channel, "name", ""),
            {role.name for role in author.roles},
            author.display_name,  # the server nickname if there is one
        )
        if answer is None:
            if self.assistant is not None and self.user is not None:
                await answer_mention(
                    message,
                    author,
                    self.assistant,
                    bot_id=self.user.id,
                    role_ids=self.settings.discord_assistant_role_ids,
                )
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
        if self.assistant_http is not None:
            await self.assistant_http.aclose()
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


def _register_commands(tree: app_commands.CommandTree, api: ApiClient, help_text: str) -> None:
    guild_list = GuildOptionsCache(api)

    @tree.command(name="guilds", description="Raid progress ranking of our guilds")
    @app_commands.describe(
        version="Retail (default) or WoW Forever",
        raid="Which raid, retail only (default: the current one)",
        tier="Which tier, Forever only (default: the newest one with a kill)",
    )
    @app_commands.choices(
        version=[
            app_commands.Choice(name="Retail", value=GameVersion.RETAIL.value),
            app_commands.Choice(name="Forever", value=GameVersion.FOREVER.value),
        ]
    )
    async def guilds(
        interaction: discord.Interaction,
        raid: app_commands.Range[str, 1, NAME_OPTION_MAX_LENGTH] | None = None,
        version: str = DEFAULT_VERSION.value,
        tier: app_commands.Range[int, 1, FOREVER_MAX_TIER_OPTION] | None = None,
    ) -> None:
        reply = guilds_reply(api, version=version, raid=raid, tier=tier, limit=GUILDS_MAX_LIMIT)
        await _answer(interaction, reply)

    @guilds.autocomplete("raid")
    async def raids(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if getattr(interaction.namespace, "version", None) == GameVersion.FOREVER.value:
            return []  # Forever has tiers, not raids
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
        guilds=(
            "all, or names with commas (none: no guild). "
            'More: pick, click the field again, type ","'
        ),
        class_name="Only this class",
        spec="Only this specialization (choose the class first)",
        role="Sort by this rating (ignored when a spec is chosen)",
    )
    @app_commands.rename(class_name="class")
    @app_commands.choices(class_name=[app_commands.Choice(name=n, value=n) for n in CLASS_NAMES])
    async def rank(
        interaction: discord.Interaction,
        guilds: app_commands.Range[str, 1, GUILDS_TEXT_MAX_LENGTH] = ALL_GUILDS_WORD,
        class_name: str | None = None,
        spec: app_commands.Range[str, 1, SPEC_OPTION_MAX_LENGTH] | None = None,
        role: RankRole = "all",
    ) -> None:
        await _answer(
            interaction,
            rank_reply(
                api,
                guilds=guilds,
                class_name=class_name,
                spec=spec,
                role=role,
            ),
        )

    @rank.autocomplete("guilds")
    async def guild_names(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        try:
            options = await guild_list.get()
        except ApiError:
            logger.warning("No guild suggestions: the API request failed")
            return []
        # The name equals the value: the client may let the user edit what is shown.
        return [
            app_commands.Choice(name=value, value=value)
            for value in guild_suggestions(current, options)
        ]

    @rank.autocomplete("spec")
    async def specs(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        # The option is called "class" for the user, and so it is in the namespace.
        return spec_choices(getattr(interaction.namespace, "class", None), current)

    @tree.command(name="tournament", description=f"Best players of {TOURNAMENT_GUILD.name}")
    @app_commands.describe(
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
        tournament_format: TournamentFormatChoice = "three_roles",
    ) -> None:
        await _answer(interaction, tournament_reply(api, tournament_format=tournament_format))

    @tree.command(name="help", description="Get information about available commands")
    async def help_command(interaction: discord.Interaction) -> None:
        reply = Reply("Available commands", (help_text,))
        await interaction.response.send_message(embed=build_embed(reply, 0))


def main() -> None:
    settings = BotSettings()
    discord.utils.setup_logging(root=True)
    Bot(settings).run(settings.discord_token.get_secret_value(), log_handler=None)


if __name__ == "__main__":
    main()
