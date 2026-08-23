"""
DevMate — AFK System.

/afk [reason] marks you away. The engagement pipeline handles:
- auto-reply when someone mentions you (reason + how long)
- automatic clearing when you send your next message
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.afk")

AFK_NICK_PREFIX = "[AFK] "


class Afk(commands.Cog):
    """Away-from-keyboard status."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="afk", description="Mark yourself as AFK. Mentioned members get an auto-reply.")
    @app_commands.describe(reason="Why are you away? (shown when people mention you)")
    @app_commands.guild_only()
    async def afk(self, interaction: discord.Interaction, reason: Optional[str] = "AFK") -> None:
        """Set AFK status."""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return

        await db.set_afk(interaction.guild.id, interaction.user.id, reason[:200])

        nick_applied = False
        me = interaction.guild.me
        if (
            not interaction.user.display_name.startswith(AFK_NICK_PREFIX)
            and me.guild_permissions.manage_nicknames
            and interaction.user.top_role < me.top_role
        ):
            new_nick = f"{AFK_NICK_PREFIX}{interaction.user.display_name}"[:32]
            try:
                await interaction.user.edit(nick=new_nick, reason="DevMate AFK marker")
                nick_applied = True
            except discord.HTTPException:
                pass

        e = ui_kit.success_embed(
            "You're marked AFK",
            f"**Reason:** {reason}\n\n"
            "I'll reply to anyone who mentions you. "
            + ("Your nickname now shows the `[AFK]` tag." if nick_applied else ""),
        )
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register Afk cog."""
    await bot.add_cog(Afk(bot))
