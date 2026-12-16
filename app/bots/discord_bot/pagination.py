"""A long answer is one message with buttons that switch its pages."""

import contextlib
from typing import Any

import discord

from app.bots.discord_bot.constants import FIRST_LAST_MIN_PAGES, PAGINATOR_TIMEOUT_SECONDS
from app.bots.discord_bot.replies import Reply


def build_embed(reply: Reply, page: int) -> discord.Embed:
    embed = discord.Embed(title=reply.title, description=reply.pages[page])
    footer = [f"Page {page + 1}/{len(reply.pages)}"] if len(reply.pages) > 1 else []
    if reply.summary:
        footer.append(reply.summary)
    if footer:
        embed.set_footer(text=" · ".join(footer))
    return embed


def build_embeds(reply: Reply) -> list[discord.Embed]:
    """Every page as its own embed of ONE message: for a reply without buttons."""
    embeds = [discord.Embed(description=page) for page in reply.pages]
    embeds[0].title = reply.title
    if reply.summary:
        embeds[-1].set_footer(text=reply.summary)
    return embeds


class Paginator(discord.ui.View):
    def __init__(self, reply: Reply, owner_id: int) -> None:
        super().__init__(timeout=PAGINATOR_TIMEOUT_SECONDS)
        self.reply = reply
        self.owner_id = owner_id
        self.page = 0
        self.message: discord.Message | None = None  # set after sending, used on timeout
        if len(reply.pages) < FIRST_LAST_MIN_PAGES:
            self.remove_item(self.first)
            self.remove_item(self.last)
        self._update_buttons()

    @property
    def last_page(self) -> int:
        return len(self.reply.pages) - 1

    def _update_buttons(self) -> None:
        self.first.disabled = self.previous.disabled = self.page == 0
        self.next.disabled = self.last.disabled = self.page == self.last_page

    async def _show(self, interaction: discord.Interaction, page: int) -> None:
        self.page = page
        self._update_buttons()
        await interaction.response.edit_message(embed=build_embed(self.reply, page), view=self)

    @discord.ui.button(label="⏮", style=discord.ButtonStyle.secondary)
    async def first(
        self, interaction: discord.Interaction, button: "discord.ui.Button[Any]"
    ) -> None:
        await self._show(interaction, 0)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def previous(
        self, interaction: discord.Interaction, button: "discord.ui.Button[Any]"
    ) -> None:
        await self._show(interaction, max(self.page - 1, 0))

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next(
        self, interaction: discord.Interaction, button: "discord.ui.Button[Any]"
    ) -> None:
        await self._show(interaction, min(self.page + 1, self.last_page))

    @discord.ui.button(label="⏭", style=discord.ButtonStyle.secondary)
    async def last(
        self, interaction: discord.Interaction, button: "discord.ui.Button[Any]"
    ) -> None:
        await self._show(interaction, self.last_page)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Run the command yourself to switch pages.", ephemeral=True
        )
        return False

    async def on_timeout(self) -> None:
        for button in self.children:
            if isinstance(button, discord.ui.Button):
                button.disabled = True
        if self.message is not None:
            # The message may be deleted, or too old to be edited.
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(view=self)
