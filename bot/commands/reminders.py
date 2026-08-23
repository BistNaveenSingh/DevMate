"""
DevMate — Personal Reminders.

- /remind <duration> <text>  (e.g. 2h30m, 45s, 1d)
- /reminder_list, /reminder_remove <id>
- Background scanner delivers due reminders via DM (falls back to channel).
- Persisted in SQLite, so reminders survive restarts.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.progression import parse_duration

logger = logging.getLogger("devmate.reminders")


class Reminders(commands.Cog):
    """Persistent reminder scheduler."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.reminder_scan_task.start()

    def cog_unload(self) -> None:
        self.reminder_scan_task.cancel()

    @tasks.loop(seconds=30)
    async def reminder_scan_task(self) -> None:
        """Deliver any due reminders."""
        if not self.bot.is_ready():
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            due = await db.due_reminders(now_iso)
        except Exception:
            logger.exception("Reminder scan failed")
            return

        for r in due:
            user = self.bot.get_user(r["user_id"])
            embed = ui_kit.info_embed(
                "⏰ Reminder",
                f"{r['text']}\n\n*Set <t:{int(datetime.fromisoformat(r['remind_at']).timestamp())}:R>*",
            )
            delivered_ok = False
            if user:
                try:
                    await user.send(embed=embed)
                    delivered_ok = True
                except discord.HTTPException:
                    pass

            if not delivered_ok:
                channel = self.bot.get_channel(r["channel_id"])
                if isinstance(channel, discord.abc.Messageable):
                    try:
                        await channel.send(content=f"⏰ <@{r['user_id']}> **Reminder:** {r['text']}", embed=None)
                        delivered_ok = True
                    except discord.HTTPException:
                        pass

            logger.info("Delivered reminder #%s (ok=%s)", r["id"], delivered_ok)
            await db.mark_reminder_delivered(r["id"])

    @reminder_scan_task.before_loop
    async def before_scan(self) -> None:
        await self.bot.wait_until_ready()

    @app_commands.command(name="remind", description="Set a personal reminder (delivered via DM).")
    @app_commands.describe(
        duration="When to remind you — e.g. 45s, 10m, 2h30m, 1d",
        text="What should you be reminded of?",
    )
    async def remind(self, interaction: discord.Interaction, duration: str, text: str) -> None:
        seconds = parse_duration(duration)
        if seconds is None:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Invalid Duration",
                    "Use formats like `45s`, `10m`, `2h30m`, `1d`, or `1w`.",
                    hint="Maximum is one year; minimum one second.",
                ),
                ephemeral=True,
            )
            return

        remind_at = datetime.now(timezone.utc) + timedelta(seconds=seconds)
        reminder_id = await db.add_reminder(
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
            channel_id=interaction.channel.id if interaction.channel else interaction.user.id,
            text=text[:500],
            remind_at=remind_at,
        )

        e = ui_kit.success_embed(
            f"Reminder #{reminder_id} Set",
            f"**{text}**\n\nI'll ping you <t:{int(remind_at.timestamp())}:R> (<t:{int(remind_at.timestamp())}:f>).",
        )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="reminder_list", description="Show your active reminders.")
    async def reminder_list(self, interaction: discord.Interaction) -> None:
        rows = await db.user_reminders(interaction.user.id)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("⏰ No Reminders", "Set one with `/remind 2h30m stretch your legs`"),
                ephemeral=True,
            )
            return

        lines = "\n".join(
            f"`#{r['id']}` • <t:{int(datetime.fromisoformat(r['remind_at']).timestamp())}:R> — {r['text'][:80]}"
            for r in rows
        )
        e = ui_kit.info_embed("⏰ Your Active Reminders", lines)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="reminder_remove", description="Cancel one of your reminders by ID.")
    @app_commands.describe(reminder_id="ID from /reminder_list")
    async def reminder_remove(self, interaction: discord.Interaction, reminder_id: int) -> None:
        count = await db.remove_reminder(reminder_id, interaction.user.id)
        if count > 0:
            await interaction.response.send_message(
                embed=ui_kit.success_embed(f"Removed #{reminder_id}"), ephemeral=True
            )
        else:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Not Found", "No active reminder with that ID belongs to you."),
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    """Register Reminders cog."""
    await bot.add_cog(Reminders(bot))
