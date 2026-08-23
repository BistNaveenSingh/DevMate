"""
DevMate — Suggestion Board.

- /suggest <text> posts a voting card to the configured suggestions channel.
- 👍/👎 buttons with live counts (one vote per member, switchable).
- Staff (Manage Server or configured staff role) get Approve/Deny buttons.
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.suggestions")

STATUS_BADGES = {
    "open": "🕒 Pending",
    "approved": "✅ Approved",
    "denied": "❌ Denied",
}


def suggestion_embed(guild: discord.Guild, author_id: int, content: str, up: int, down: int, status: str) -> discord.Embed:
    color = ui_kit.COLOR_PRIMARY if status == "open" else (ui_kit.COLOR_SUCCESS if status == "approved" else ui_kit.COLOR_DANGER)
    e = discord.Embed(
        title=f"💡 Suggestion — {STATUS_BADGES.get(status, status.title())}",
        description=content,
        color=color,
        timestamp=discord.utils.utcnow(),
    )
    e.set_author(name=f"Suggested by <@{author_id}>")
    total = max(1, up + down)
    score = up - down
    bar = "█" * round((up / total) * 10) + "░" * (10 - round((up / total) * 10))
    e.add_field(name="Community Vote", value=f"👍 {up}  •  👎 {down}\n`{bar}` Score: **{score:+d}**", inline=False)
    ui_kit.brand_footer(e, guild, text="DevMate Suggestions")
    return e


class SuggestionView(discord.ui.View):
    """Vote + staff moderation buttons for one suggestion."""

    def __init__(self, message_id: int) -> None:
        super().__init__(timeout=None)
        self.message_id = message_id

    async def _is_staff(self, interaction: discord.Interaction) -> bool:
        if interaction.user.guild_permissions.manage_guild:
            return True
        settings = await db.get_guild_settings(interaction.guild.id)
        staff_role = settings.get("staff_role_id")
        roles = getattr(interaction.user, "roles", [])
        return bool(staff_role and any(r.id == staff_role for r in roles))

    @discord.ui.button(label="Upvote", style=discord.ButtonStyle.success, emoji="👍", custom_id="sugg_up")
    async def upvote(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._vote(interaction, +1)

    @discord.ui.button(label="Downvote", style=discord.ButtonStyle.secondary, emoji="👎", custom_id="sugg_down")
    async def downvote(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._vote(interaction, -1)

    async def _vote(self, interaction: discord.Interaction, direction: int) -> None:
        row = await db.fetch_one("SELECT votes_up, votes_down FROM suggestions WHERE message_id = ?", (self.message_id,))
        if not row:
            await interaction.response.send_message(embed=ui_kit.error_embed("Suggestion Missing"), ephemeral=True)
            return

        # One vote per user: store choice in poll_votes-style table? Keep simple: re-vote toggles counts via delta table in memory is wrong across restarts.
        # Use the poll_votes table as a generic vote ledger (message_id scoped).
        previous = await db.fetch_one(
            "SELECT choice FROM poll_votes WHERE message_id = ? AND user_id = ?", (self.message_id, interaction.user.id)
        )
        new_choice = 1 if direction > 0 else 0

        up, down = row["votes_up"], row["votes_down"]
        if previous:
            old = int(previous["choice"])
            if old == 1 and new_choice == 0:
                up -= 1; down += 1
            elif old == 0 and new_choice == 1:
                down -= 1; up += 1
            else:
                await interaction.response.send_message(
                    embed=ui_kit.info_embed("Already Voted", "You already voted this way!"), ephemeral=True
                )
                return
        else:
            if new_choice == 1:
                up += 1
            else:
                down += 1

        await db.cast_vote(self.message_id, interaction.user.id, new_choice)
        await db.update_suggestion_counts(self.message_id, max(0, up), max(0, down))

        sugg = await db.fetch_one("SELECT author_id, content, status FROM suggestions WHERE message_id = ?", (self.message_id,))
        e = suggestion_embed(interaction.guild, sugg["author_id"], sugg["content"], max(0, up), max(0, down), sugg["status"])
        await interaction.response.edit_message(embed=e)

    @discord.ui.button(label="Approve", style=discord.ButtonStyle.success, emoji="✅", custom_id="sugg_approve", row=1)
    async def approve(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._is_staff(interaction):
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Staff Only", "Only staff can decide suggestions."), ephemeral=True
            )
            return
        row = await db.fetch_one(
            "SELECT author_id, content, votes_up, votes_down FROM suggestions WHERE message_id = ?",
            (self.message_id,),
        )
        if not row:
            await interaction.response.send_message(embed=ui_kit.error_embed("Suggestion Missing"), ephemeral=True)
            return
        await self._finalize(interaction, "approved", row)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger, emoji="❌", custom_id="sugg_deny", row=1)
    async def deny(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not await self._is_staff(interaction):
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Staff Only", "Only staff can decide suggestions."), ephemeral=True
            )
            return
        row = await db.fetch_one(
            "SELECT author_id, content, votes_up, votes_down FROM suggestions WHERE message_id = ?",
            (self.message_id,),
        )
        if not row:
            await interaction.response.send_message(embed=ui_kit.error_embed("Suggestion Missing"), ephemeral=True)
            return
        await self._finalize(interaction, "denied", row)

    async def _finalize(self, interaction: discord.Interaction, status: str, row: dict) -> None:
        await db.set_suggestion_status(self.message_id, status)
        e = suggestion_embed(interaction.guild, row["author_id"], row["content"], row["votes_up"], row["votes_down"], status)
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(embed=e, view=self)


class Suggestions(commands.Cog):
    """Suggestion board system."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Re-register views for open suggestions after restarts."""
        try:
            open_rows = await db.get_open_suggestions()
            for row in open_rows:
                self.bot.add_view(SuggestionView(row["message_id"]))
            if open_rows:
                logger.info("Restored %d open suggestion(s)", len(open_rows))
        except Exception:
            logger.exception("Suggestion restore failed")

    def _resolve_channel_sync(self, guild: discord.Guild, channel_id: Optional[int]) -> Optional[discord.TextChannel]:
        ch = guild.get_channel(channel_id) if channel_id else None
        return ch if isinstance(ch, discord.TextChannel) else None

    @app_commands.command(name="suggest", description="Submit a suggestion to the server's suggestion board.")
    @app_commands.describe(text="Your suggestion — be specific!")
    @app_commands.guild_only()
    async def suggest(self, interaction: discord.Interaction, text: str) -> None:
        """Post a votable suggestion."""
        if not interaction.guild:
            return

        settings = await db.get_guild_settings(interaction.guild.id)
        channel = self._resolve_channel_sync(interaction.guild, settings.get("suggestions_channel_id"))
        if channel is None:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Suggestions Not Configured",
                    "This server has no suggestion board yet.",
                    hint="An admin can set one with `/suggest_channel set` or the `/setup` wizard.",
                ),
                ephemeral=True,
            )
            return

        e = suggestion_embed(interaction.guild, interaction.user.id, text[:1000], 0, 0, "open")
        msg = await channel.send(embed=e)
        view = SuggestionView(msg.id)
        await msg.edit(view=view)
        await db.save_suggestion(msg.id, interaction.guild.id, interaction.user.id, text[:1000])

        await interaction.response.send_message(
            embed=ui_kit.success_embed("Suggestion Submitted", f"Track it in {channel.mention}!"),
            ephemeral=True,
        )

    @app_commands.command(name="suggest_channel", description="Set or clear the suggestion board channel.")
    @app_commands.describe(channel="Channel for suggestion cards (omit with action=remove)")
    @app_commands.choices(action=[app_commands.Choice(name="set", value="set"), app_commands.Choice(name="remove", value="remove")])
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def suggest_channel(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if not interaction.guild:
            return
        if action.value == "set":
            target = channel or interaction.channel
            if not isinstance(target, discord.TextChannel):
                await interaction.response.send_message(embed=ui_kit.error_embed("Pick a text channel."), ephemeral=True)
                return
            await db.set_guild_setting(interaction.guild.id, "suggestions_channel_id", target.id)
            await interaction.response.send_message(
                embed=ui_kit.success_embed("Suggestion Board Set", f"Members can suggest in {target.mention}."),
                ephemeral=True,
            )
        else:
            await db.set_guild_setting(interaction.guild.id, "suggestions_channel_id", None)
            await interaction.response.send_message(
                embed=ui_kit.info_embed("Suggestion Board Removed"), ephemeral=True
            )


async def setup(bot: commands.Bot) -> None:
    """Register Suggestions cog."""
    await bot.add_cog(Suggestions(bot))
