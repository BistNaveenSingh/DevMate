"""
DevMate — Status & Activity Rotation Service.

Rotates presence activities periodically (Watching, Playing, Listening)
and allows administrators to set custom statuses dynamically.
"""

import itertools
import logging
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

logger = logging.getLogger("devmate.presence")


class PresenceManager(commands.Cog):
    """Cog managing status & activity rotation."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._activities = [
            ("Watching", "over {guilds} servers | /help"),
            ("Playing", "DevMate AI Coding Assistant"),
            ("Listening", "for member questions | /template"),
            ("Watching", "{members} members learn & build"),
            ("Competing", "in High Performance Discord Bots"),
        ]
        self._activity_cycle = itertools.cycle(self._activities)
        self.rotate_status_task.start()

    def cog_unload(self) -> None:
        """Stop background tasks on cog unload."""
        self.rotate_status_task.cancel()

    @tasks.loop(minutes=5)
    async def rotate_status_task(self) -> None:
        """Rotate bot activity every 5 minutes."""
        if not self.bot.is_ready():
            return

        act_type_str, template = next(self._activity_cycle)
        guilds_count = len(self.bot.guilds)
        members_count = sum(g.member_count or 0 for g in self.bot.guilds)

        text = template.format(guilds=guilds_count, members=members_count)

        if act_type_str == "Watching":
            activity = discord.Activity(type=discord.ActivityType.watching, name=text)
        elif act_type_str == "Listening":
            activity = discord.Activity(type=discord.ActivityType.listening, name=text)
        elif act_type_str == "Competing":
            activity = discord.Activity(type=discord.ActivityType.competing, name=text)
        else:
            activity = discord.Game(name=text)

        await self.bot.change_presence(activity=activity, status=discord.Status.online)
        logger.debug("Updated bot presence to: %s %s", act_type_str, text)

    @rotate_status_task.before_loop
    async def before_rotate(self) -> None:
        """Wait until the bot is ready before starting the loop."""
        try:
            await self.bot.wait_until_ready()
        except RuntimeError:
            pass

    @app_commands.command(name="status_set", description="Set a custom bot status and activity message.")
    @app_commands.describe(
        activity_type="Type of activity (Playing, Watching, Listening, Competing)",
        text="The custom status text",
        status="Online status (online, idle, dnd)",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def status_set(
        self,
        interaction: discord.Interaction,
        activity_type: str,
        text: str,
        status: Optional[str] = "online",
    ) -> None:
        """Manually override the bot presence."""
        status_map = {
            "online": discord.Status.online,
            "idle": discord.Status.idle,
            "dnd": discord.Status.dnd,
        }
        target_status = status_map.get(status.lower(), discord.Status.online)

        act_lower = activity_type.lower()
        if "watch" in act_lower:
            act = discord.Activity(type=discord.ActivityType.watching, name=text)
        elif "listen" in act_lower:
            act = discord.Activity(type=discord.ActivityType.listening, name=text)
        elif "compet" in act_lower:
            act = discord.Activity(type=discord.ActivityType.competing, name=text)
        else:
            act = discord.Game(name=text)

        await self.bot.change_presence(activity=act, status=target_status)
        await interaction.response.send_message(
            f"✅ Bot presence updated to **{activity_type.title()} {text}** ({target_status.name}).",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    """Register PresenceManager cog."""
    await bot.add_cog(PresenceManager(bot))
