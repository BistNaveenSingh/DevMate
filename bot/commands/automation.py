"""
DevMate — Automation Commands.

Provides slash commands for:
- Autoresponders (/autoresponder_add, /autoresponder_list, /autoresponder_delete)
- Sticky Messages (/sticky_set, /sticky_remove)
- Temporary Voice Channel Hub (/setup_voice_generator)
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.automation")

COLOR_PRIMARY = discord.Color.from_rgb(52, 152, 219)
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)


class Automation(commands.Cog):
    """Automation suite for server workflows."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. Autoresponders ────────────────────────────────────────────────────
    @app_commands.command(name="autoresponder_add", description="Add an automated reply to trigger words or phrases.")
    @app_commands.describe(
        trigger="The word or sentence that activates the response",
        response="The response message to send",
        match_mode="Exact match or contains match",
    )
    @app_commands.choices(
        match_mode=[
            app_commands.Choice(name="Exact Match", value="exact"),
            app_commands.Choice(name="Contains Keyword", value="contains"),
        ]
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def autoresponder_add(
        self,
        interaction: discord.Interaction,
        trigger: str,
        response: str,
        match_mode: app_commands.Choice[str],
    ) -> None:
        """Add an autoresponder rule to the database."""
        if not interaction.guild:
            return

        ar_id = await db.add_autoresponder(interaction.guild.id, trigger, response, match_mode.value)
        await interaction.response.send_message(
            f"✅ Added Autoresponder `#{ar_id}`:\n**Trigger:** `{trigger}` ({match_mode.name})\n**Response:** {response}",
        )

    @app_commands.command(name="autoresponder_list", description="View all active autoresponders in this server.")
    async def autoresponder_list(self, interaction: discord.Interaction) -> None:
        """List all active autoresponder triggers."""
        if not interaction.guild:
            return

        items = await db.get_autoresponders(interaction.guild.id)
        if not items:
            await interaction.response.send_message("ℹ️ No autoresponders configured for this server.", ephemeral=True)
            return

        embed = discord.Embed(title=f"🤖 Autoresponders ({len(items)})", color=COLOR_PRIMARY)
        for ar in items[:15]:
            embed.add_field(
                name=f"ID #{ar['id']} • `{ar['trigger_text']}` [{ar['match_mode']}]",
                value=ar["response_text"][:100],
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="autoresponder_delete", description="Remove an autoresponder by ID.")
    @app_commands.describe(ar_id="ID of the autoresponder to delete")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def autoresponder_delete(self, interaction: discord.Interaction, ar_id: int) -> None:
        """Delete an autoresponder."""
        if not interaction.guild:
            return

        count = await db.delete_autoresponder(interaction.guild.id, ar_id)
        if count > 0:
            await interaction.response.send_message(f"✅ Deleted autoresponder `#{ar_id}`.")
        else:
            await interaction.response.send_message(f"❌ Autoresponder `#{ar_id}` not found.", ephemeral=True)

    # ── 2. Sticky Messages ───────────────────────────────────────────────────
    @app_commands.command(name="sticky_set", description="Stick a message to the bottom of a channel permanently.")
    @app_commands.describe(channel="Target channel", content="Sticky message content to display")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def sticky_set(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        content: str,
    ) -> None:
        """Set a sticky message for a channel."""
        if not interaction.guild:
            return

        await db.set_sticky_message(channel.id, interaction.guild.id, content)

        # Post initial sticky message
        embed = discord.Embed(
            description=f"📌 **STICKY NOTE:**\n\n{content}",
            color=COLOR_PRIMARY,
        )
        msg = await channel.send(embed=embed)
        await db.update_sticky_last_id(channel.id, msg.id)

        await interaction.response.send_message(f"✅ Sticky message set in {channel.mention}!", ephemeral=True)

    @app_commands.command(name="sticky_remove", description="Remove sticky message from a channel.")
    @app_commands.describe(channel="Target channel")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def sticky_remove(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        """Remove sticky message configuration."""
        count = await db.remove_sticky_message(channel.id)
        if count > 0:
            await interaction.response.send_message(f"✅ Sticky message removed from {channel.mention}.")
        else:
            await interaction.response.send_message(f"ℹ️ No sticky message found in {channel.mention}.", ephemeral=True)

    # ── 3. Join-to-Create Voice Generator ────────────────────────────────────
    @app_commands.command(name="setup_voice_generator", description="Create a Join-to-Create voice channel hub.")
    @app_commands.describe(channel_name="Name for the generator voice room (e.g. ➕ Join to Create)")
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_voice_generator(
        self,
        interaction: discord.Interaction,
        channel_name: Optional[str] = "➕ Join to Create",
    ) -> None:
        """Create the temporary voice generator channel."""
        if not interaction.guild:
            return

        category = await interaction.guild.create_category("🔊 Voice Rooms")
        gen_vc = await interaction.guild.create_voice_channel(name=channel_name or "➕ Join to Create", category=category)

        await interaction.response.send_message(
            f"✅ Voice generator created: {gen_vc.mention}! When members join this channel, DevMate will automatically spawn private voice rooms.",
        )


async def setup(bot: commands.Bot) -> None:
    """Register Automation cog."""
    await bot.add_cog(Automation(bot))
