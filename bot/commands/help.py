"""
/help — List available commands.

Builds a rich embed so the help output looks clean in Discord.
"""

import discord
from discord import app_commands
from discord.ext import commands


class Help(commands.Cog):
    """Cog that provides the /help command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Show all available DevMate commands.")
    async def help_command(self, interaction: discord.Interaction) -> None:
        """Send an embed listing every registered slash command."""
        embed = discord.Embed(
            title="📖 DevMate Commands",
            description="Here's everything I can do right now:",
            color=discord.Color.blurple(),
        )

        # Gather all registered app commands
        app_commands_list = self.bot.tree.get_commands()

        if app_commands_list:
            for cmd in sorted(app_commands_list, key=lambda c: c.name):
                if isinstance(cmd, app_commands.Group):
                    sub_lines = []
                    for sub in cmd.commands:
                        sub_lines.append(f"• `/{cmd.name} {sub.name}` — {sub.description}")
                    embed.add_field(
                        name=f"📁 /{cmd.name} Group",
                        value="\n".join(sub_lines) if sub_lines else cmd.description or "No description.",
                        inline=False,
                    )
                else:
                    embed.add_field(
                        name=f"/{cmd.name}",
                        value=cmd.description or "No description.",
                        inline=False,
                    )
        else:
            embed.add_field(
                name="No commands found",
                value="Commands haven't synced yet. Try again in a moment.",
                inline=False,
            )

        embed.set_footer(text="DevMate — Server Builder & Assistant")
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(Help(bot))
