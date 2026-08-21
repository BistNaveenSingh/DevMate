"""
DevMate — Embed Builder Studio & Customizer.

Provides:
- Interactive Modal Embed Builder (/embed_builder)
- Raw JSON Embed Dispatcher (/embed_json)
"""

import json
import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger("devmate.embed_studio")


class EmbedBuilderModal(discord.ui.Modal, title="🎨 DevMate Embed Builder"):
    """Interactive Discord modal for constructing custom embeds."""

    embed_title = discord.ui.TextInput(
        label="Embed Title",
        placeholder="Enter embed title...",
        required=False,
        max_length=256,
    )
    embed_desc = discord.ui.TextInput(
        label="Embed Description",
        placeholder="Enter main text content / markdown...",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=4000,
    )
    embed_color = discord.ui.TextInput(
        label="Color Hex (e.g. #3498DB or 3498DB)",
        placeholder="#3498DB",
        required=False,
        max_length=7,
    )
    embed_image = discord.ui.TextInput(
        label="Banner Image URL",
        placeholder="https://example.com/banner.png",
        required=False,
    )
    embed_thumbnail = discord.ui.TextInput(
        label="Thumbnail Icon URL",
        placeholder="https://example.com/icon.png",
        required=False,
    )

    def __init__(self, target_channel: discord.TextChannel) -> None:
        super().__init__()
        self.target_channel = target_channel

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """Construct and send the embed."""
        color_val = discord.Color.from_rgb(52, 152, 219)
        if self.embed_color.value:
            hex_str = self.embed_color.value.replace("#", "").strip()
            try:
                color_val = discord.Color(int(hex_str, 16))
            except ValueError:
                pass

        embed = discord.Embed(
            title=self.embed_title.value or None,
            description=self.embed_desc.value,
            color=color_val,
            timestamp=discord.utils.utcnow(),
        )

        if self.embed_image.value and self.embed_image.value.startswith(("http://", "https://")):
            embed.set_image(url=self.embed_image.value)

        if self.embed_thumbnail.value and self.embed_thumbnail.value.startswith(("http://", "https://")):
            embed.set_thumbnail(url=self.embed_thumbnail.value)

        embed.set_footer(text=f"Sent via DevMate • Author: {interaction.user.display_name}")

        await self.target_channel.send(embed=embed)
        await interaction.response.send_message(f"✅ Embed sent successfully to {self.target_channel.mention}!", ephemeral=True)


class EmbedStudio(commands.Cog):
    """Embed Designer & Visual Studio."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="embed_builder", description="Launch the interactive modal embed designer studio.")
    @app_commands.describe(channel="Channel where the custom embed should be published")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embed_builder(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None) -> None:
        """Open the modal builder UI."""
        target_channel = channel or interaction.channel
        if not isinstance(target_channel, discord.TextChannel):
            await interaction.response.send_message("❌ Target must be a text channel.", ephemeral=True)
            return

        modal = EmbedBuilderModal(target_channel=target_channel)
        await interaction.response.send_modal(modal)

    @app_commands.command(name="embed_json", description="Send an embed directly using standard Discord JSON.")
    @app_commands.describe(
        channel="Destination channel",
        json_data="Raw Discord embed JSON string",
    )
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embed_json(self, interaction: discord.Interaction, channel: discord.TextChannel, json_data: str) -> None:
        """Parse raw JSON dict into a Discord embed."""
        try:
            data = json.loads(json_data)
            embed = discord.Embed.from_dict(data)
            await channel.send(embed=embed)
            await interaction.response.send_message(f"✅ Embed published to {channel.mention}!", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Invalid embed JSON: `{e}`", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register EmbedStudio cog."""
    await bot.add_cog(EmbedStudio(bot))
