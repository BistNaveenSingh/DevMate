"""
DevMate Views — reusable interactive components.

- ConfirmView: author-gated ✅/❌ confirmation for destructive actions.
- Paginator: ◀ ▶ page navigation for long embed lists.
"""

from typing import List, Optional

import discord


class ConfirmView(discord.ui.View):
    """
    Two-button confirm/cancel prompt. Only the initiating user can click.

    Usage:
        view = ConfirmView(user)
        await interaction.response.send_message(embed=..., view=view, ephemeral=True)
        await view.wait()
        if view.confirmed: ...
    """

    def __init__(self, user: discord.abc.User, timeout: float = 120) -> None:
        super().__init__(timeout=timeout)
        self.user = user
        self.confirmed: Optional[bool] = None
        self.reason: Optional[str] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user.id:
            await interaction.response.send_message(
                "🔒 This menu belongs to someone else.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.confirmed = True
        button.disabled = True
        self.cancel_button.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary, emoji="❌")
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.confirmed = False
        button.disabled = True
        self.confirm.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()


class Paginator(discord.ui.View):
    """
    Embed paginator with first/prev/next/last controls.

    Usage:
        view = Paginator(pages=[embed1, embed2], user=interaction.user)
        await interaction.response.send_message(embed=view.current, view=view)
    """

    def __init__(
        self,
        pages: List[discord.Embed],
        user: Optional[discord.abc.User] = None,
        timeout: float = 180,
        ephemeral: bool = False,
    ) -> None:
        super().__init__(timeout=timeout)
        if not pages:
            raise ValueError("Paginator requires at least one page")
        self.pages = pages
        self.user = user
        self.index = 0
        self.message: Optional[discord.Message] = None

        single = len(pages) <= 1
        for item in (self.first_page, self.prev_page, self.next_page, self.last_page):
            item.disabled = single

    @property
    def current(self) -> discord.Embed:
        return self.pages[self.index]

    def _sync_buttons(self) -> None:
        at_start = self.index == 0
        at_end = self.index == len(self.pages) - 1
        self.first_page.disabled = at_start or len(self.pages) == 1
        self.prev_page.disabled = at_start or len(self.pages) == 1
        self.next_page.disabled = at_end or len(self.pages) == 1
        self.last_page.disabled = at_end or len(self.pages) == 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.user and interaction.user.id != self.user.id:
            await interaction.response.send_message(
                "🔒 Use the command yourself to browse these pages.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self) -> None:
        if self.message:
            try:
                for item in (self.first_page, self.prev_page, self.next_page, self.last_page):
                    item.disabled = True
                await self.message.edit(view=self)
            except Exception:
                pass

    @discord.ui.button(emoji="⏮", style=discord.ButtonStyle.secondary)
    async def first_page(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index = 0
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.current, view=self)

    @discord.ui.button(emoji="◀", style=discord.ButtonStyle.primary)
    async def prev_page(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index = max(0, self.index - 1)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.current, view=self)

    @discord.ui.button(emoji="▶", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index = min(len(self.pages) - 1, self.index + 1)
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.current, view=self)

    @discord.ui.button(emoji="⏭", style=discord.ButtonStyle.secondary)
    async def last_page(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index = len(self.pages) - 1
        self._sync_buttons()
        await interaction.response.edit_message(embed=self.current, view=self)


def paginate_fields(
    base_embed: discord.Embed,
    fields: List[tuple],
    per_page: int = 10,
    footer_suffix: str = "",
) -> List[discord.Embed]:
    """
    Split a list of (name, value, inline) field tuples across pages,
    stamping 'Page X of Y' onto each page's footer.
    """
    chunks = [fields[i : i + per_page] for i in range(0, len(fields), per_page)] or [[]]
    total = len(chunks)
    pages: List[discord.Embed] = []
    for i, chunk in enumerate(chunks, start=1):
        e = discord.Embed.from_dict(base_embed.to_dict())
        for name, value, inline in chunk:
            e.add_field(name=name, value=value, inline=inline)
        suffix = f" • {footer_suffix}" if footer_suffix else ""
        e.set_footer(text=f"Page {i}/{total}{suffix}")
        pages.append(e)
    return pages
