"""
DevMate — Interactive Polls.

- /poll create: 2-10 options (pipe-separated), optional auto-close timer.
- Numbered button voting, one vote per user, switchable.
- Live bar-chart results rendered into the embed on every vote.
- Views restored after restarts; expired timers close automatically.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.polls")

POLL_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
MAX_OPTIONS = len(POLL_EMOJIS)
BAR_LEN = 12


def render_bar(count: int, total: int) -> str:
    filled = round((count / total) * BAR_LEN) if total else 0
    return "█" * filled + "░" * (BAR_LEN - filled)


def poll_embed(guild: discord.Guild, poll: dict, tallies: dict, total_votes: int) -> discord.Embed:
    """Render the live poll card with progress bars."""
    options: List[str] = poll["options"]
    closed = bool(poll.get("is_closed"))
    end_time = poll.get("end_time")

    lines = []
    top = max(tallies.values()) if tallies else 0
    for idx, option in enumerate(options):
        count = tallies.get(idx, 0)
        pct = int((count / total_votes) * 100) if total_votes else 0
        marker = " 👑" if total_votes and count == top else ""
        lines.append(f"{POLL_EMOJIS[idx]} **{option}**{marker}\n`{render_bar(count, total_votes)}` `{pct}%` ({count})")

    if closed:
        status = "**🏁 This poll has closed.**"
    else:
        status = f"**Total votes:** {total_votes}"
        if end_time:
            end_ts = int(datetime.fromisoformat(end_time).timestamp())
            status += f" • Closes <t:{end_ts}:R>"

    e = discord.Embed(
        title=f"📊 {poll['question']}",
        description="\n".join(lines) + f"\n\n{status}",
        color=ui_kit.COLOR_PRIMARY,
    )
    ui_kit.brand_footer(e, guild, text="DevMate Polls • click a number to vote")
    return e


class PollView(discord.ui.View):
    """Numbered voting buttons — persistent per poll message."""

    def __init__(self, message_id: int, option_count: int) -> None:
        super().__init__(timeout=None)
        self.message_id = message_id
        for i in range(min(option_count, MAX_OPTIONS)):
            button = discord.ui.Button(
                label=str(i + 1),
                emoji=POLL_EMOJIS[i],
                style=discord.ButtonStyle.secondary,
                custom_id=f"devmate_poll:{message_id}:{i}",
            )
            button.callback = self._make_callback(i)
            self.add_item(button)

    def _make_callback(self, index: int):
        async def callback(interaction: discord.Interaction) -> None:
            poll = await db.get_poll(self.message_id)
            if not poll or poll.get("is_closed"):
                await interaction.response.send_message(
                    embed=ui_kit.error_embed("Poll Closed", "This poll is no longer accepting votes."),
                    ephemeral=True,
                )
                return

            await db.cast_vote(self.message_id, interaction.user.id, index)
            tallies = await db.tally_votes(self.message_id)
            total = sum(tallies.values())

            e = poll_embed(interaction.guild, poll, tallies, total)
            await interaction.response.edit_message(embed=e)
            chosen = poll["options"][index]
            await interaction.followup.send(
                embed=ui_kit.success_embed(
                    "Vote Recorded",
                    f"You voted for **{chosen}** ({tallies.get(index, 0)} votes).\n"
                    "*Click another number to change your vote.*",
                ),
                ephemeral=True,
            )

        return callback


class Polls(commands.Cog):
    """Interactive polling system."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Restore open poll views and reschedule timed polls after restarts."""
        try:
            open_polls = await db.get_open_polls()
            now = datetime.now(timezone.utc)
            for poll in open_polls:
                self.bot.add_view(PollView(poll["message_id"], len(poll["options"])))
                if poll.get("end_time"):
                    end = datetime.fromisoformat(poll["end_time"])
                    delay = max(0.0, (end - now).total_seconds())
                    self.bot.loop.create_task(self._auto_close(poll["message_id"], poll["channel_id"], delay))
            if open_polls:
                logger.info("Restored %d open poll(s)", len(open_polls))
        except Exception:
            logger.exception("Poll restoration failed")

    async def _auto_close(self, message_id: int, channel_id: int, delay: float) -> None:
        await discord.utils.sleep_until(discord.utils.utcnow() + timedelta(seconds=delay))
        poll = await db.get_poll(message_id)
        channel = self.bot.get_channel(channel_id)
        if not poll or poll.get("is_closed") or not isinstance(channel, discord.TextChannel):
            return

        await db.close_poll(message_id)
        tallies = await db.tally_votes(message_id)
        try:
            msg = await channel.fetch_message(message_id)
            final = poll_embed(channel.guild, {**poll, "is_closed": True}, tallies, sum(tallies.values()))
            await msg.edit(embed=final)
            await channel.send(
                embed=ui_kit.info_embed("📊 Poll Ended", f"**{poll['question']}** — final results above!")
            )
        except Exception as err:
            logger.debug("Timed poll close failed: %s", err)

    @app_commands.command(name="poll", description="Create an interactive poll with live results.")
    @app_commands.describe(
        question="What are you asking?",
        options="2-10 choices separated by |  (e.g. Pizza|Sushi|Tacos)",
        duration_minutes="Optional auto-close timer in minutes",
    )
    @app_commands.guild_only()
    async def poll_create(
        self,
        interaction: discord.Interaction,
        question: str,
        options: str,
        duration_minutes: Optional[int] = None,
    ) -> None:
        """Launch a live poll."""
        if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
            return

        choices = [c.strip() for c in options.split("|") if c.strip()]
        if len(choices) < 2 or len(choices) > MAX_OPTIONS:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Invalid Options",
                    f"Provide between **2 and {MAX_OPTIONS}** choices separated by `|`.",
                ),
                ephemeral=True,
            )
            return

        end_time = None
        if duration_minutes is not None:
            if duration_minutes < 1 or duration_minutes > 60 * 24 * 7:
                await interaction.response.send_message(
                    embed=ui_kit.error_embed("Invalid Duration", "Polls can run 1 minute to 7 days."),
                    ephemeral=True,
                )
                return
            end_time = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)

        placeholder = {"options": choices, "question": question, "is_closed": False, "end_time": end_time.isoformat() if end_time else None}
        e = poll_embed(interaction.guild, placeholder, {}, 0)

        msg = await interaction.channel.send(embed=e)
        view = PollView(msg.id, len(choices))
        await msg.edit(view=view)

        await db.create_poll(
            message_id=msg.id,
            guild_id=interaction.guild.id,
            channel_id=interaction.channel.id,
            author_id=interaction.user.id,
            question=question,
            options_json=json.dumps(choices),
            end_time=end_time,
        )

        await interaction.response.send_message(
            embed=ui_kit.success_embed("Poll Live", f"Posted in {interaction.channel.mention}."),
            ephemeral=True,
        )

        if end_time:
            delay = max(0.0, (end_time - datetime.now(timezone.utc)).total_seconds())
            self.bot.loop.create_task(self._auto_close(msg.id, interaction.channel.id, delay))

    @app_commands.command(name="poll_close", description="Close one of your polls and show final results.")
    @app_commands.describe(message_id="Right-click the poll message → Copy Message ID")
    @app_commands.guild_only()
    async def poll_close(self, interaction: discord.Interaction, message_id: str) -> None:
        """Manually close a poll."""
        try:
            mid = int(message_id.strip())
        except ValueError:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Invalid ID", "Message IDs are numeric."), ephemeral=True
            )
            return

        poll = await db.get_poll(mid)
        if not poll or poll.get("is_closed"):
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Not Found", "No open poll with that message ID."), ephemeral=True
            )
            return

        is_owner = poll["author_id"] == interaction.user.id
        if not is_owner and not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Not Your Poll", "Only the poll creator or moderators can close it."),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        await self._auto_close(mid, poll["channel_id"], 0)
        await interaction.followup.send(
            embed=ui_kit.success_embed("Poll Closed", "Final results posted in the poll message."),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    """Register Polls cog."""
    await bot.add_cog(Polls(bot))
