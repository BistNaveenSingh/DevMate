"""
/ping — Basic latency check.

This is the simplest possible slash command.
It replies with "Pong!" and the bot's round-trip latency.
"""

import discord
from discord import app_commands
from discord.ext import commands


class Ping(commands.Cog):
    """Cog that provides the /ping command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="ping", description="Check if DevMate is alive.")
    async def ping(self, interaction: discord.Interaction) -> None:
        """Respond with Pong! and the bot's latency in milliseconds."""
        latency_ms = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            f"🏓 Pong!  Latency: **{latency_ms} ms**"
        )


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(Ping(bot))
