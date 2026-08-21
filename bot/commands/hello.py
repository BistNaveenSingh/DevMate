"""
/hello — Welcome greeting.

Greets the user by name to make the bot feel interactive.
"""

import discord
from discord import app_commands
from discord.ext import commands


class Hello(commands.Cog):
    """Cog that provides the /hello command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="hello", description="Get a welcome message from DevMate.")
    async def hello(self, interaction: discord.Interaction) -> None:
        """Send a friendly welcome message."""
        username = interaction.user.display_name
        await interaction.response.send_message(
            f"👋 Welcome to **DevMate**, {username}!\n"
            f"I'm your AI-powered coding assistant. "
            f"Type `/help` to see what I can do."
        )


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(Hello(bot))
