"""
DevMate — Daily LeetCode Challenge Broadcaster.

- /daily set|remove|preview|status — per-server schedule (channel + local
  time + UTC offset), supporting text channels AND forum channels.
- One-minute scheduler posts the official LeetCode daily problem, with
  catch-up after downtime and exactly-once delivery per day.
- Persistent "I Solved This" button: one claim per member per day grants
  difficulty-based XP through the shared engagement engine.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.services import leetcode
from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.progression import CHALLENGE_XP, should_post_daily

logger = logging.getLogger("devmate.daily_challenge")

DIFFICULTY_EMOJI = {"Easy": "🟢", "Medium": "🟡", "Hard": "🔴"}
SOLVE_CUSTOM_ID = "devmate_leet_solve"


def daily_embed(guild: discord.Guild, q: dict) -> discord.Embed:
    """Build the broadcast card for a normalized LeetCode daily payload."""
    from bot.commands.challenges import DIFFICULTY_COLORS  # single source of truth

    color = DIFFICULTY_COLORS.get(q["difficulty"], ui_kit.COLOR_PRIMARY)
    emoji = DIFFICULTY_EMOJI.get(q["difficulty"], "🧩")
    topics = " ".join(f"`{t}`" for t in q["topics"][:6]) or "`general`"
    xp_reward = CHALLENGE_XP.get(q["difficulty"], 50)

    premium_note = "\n🔒 *Premium problem — subscription required to solve.*" if q["premium"] else ""
    e = discord.Embed(
        title=f"{emoji} {q['question_id']}. {q['title']}",
        description=(
            f"{topics}\n\n"
            f"🎯 **{q['ac_rate']:.1f}%** acceptance\n"
            f"🏅 Reward: `{xp_reward} XP` via the button below"
            f"{premium_note}"
        ),
        color=color,
    )
    lc_date = q.get("date") or datetime.now(timezone.utc).date().isoformat()
    ui_kit.brand_footer(e, guild, text=f"LeetCode Daily • {lc_date}")
    return e


class LeetCodeSolveView(discord.ui.View):
    """
    Persistent claim button. ONE instance serves every daily post forever:
    date + difficulty are read back from the message's own embed, so nothing
    needs re-registering per broadcast.
    """

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="I Solved This", style=discord.ButtonStyle.success, emoji="✅", custom_id=SOLVE_CUSTOM_ID)
    async def solved(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not interaction.guild or not interaction.message or not interaction.message.embeds:
            return

        embed = interaction.message.embeds[0]
        footer = embed.footer.text or ""
        # Footer format: "LeetCode Daily • YYYY-MM-DD"
        claim_date = (
            footer.rsplit("•", 1)[-1].strip()
            if "•" in footer
            else datetime.now(timezone.utc).date().isoformat()
        )
        difficulty = self._difficulty_from(embed)
        xp_amount = CHALLENGE_XP.get(difficulty, 50)

        fresh = await db.claim_daily(interaction.guild.id, interaction.user.id, claim_date)
        if not fresh:
            await interaction.response.send_message(
                embed=ui_kit.info_embed(
                    "Already Claimed",
                    "You already collected today's reward. See you tomorrow! ☀️",
                ),
                ephemeral=True,
            )
            return

        engagement = interaction.client.get_cog("Engagement")
        if engagement is not None:
            await engagement.grant_xp(interaction.guild, interaction.user, xp_amount)

        row = await db.get_member_xp(interaction.guild.id, interaction.user.id)
        e = ui_kit.success_embed(
            "Daily Solved! 🎉",
            (
                f"+`{xp_amount} XP` for today's {difficulty} problem.\n"
                f"You're now **Level {row['level']}** with `{row['xp']:,} XP` "
                f"(🔥 {row['streak']}-day streak)."
            ),
        )
        await interaction.response.send_message(embed=e, ephemeral=True)

    @staticmethod
    def _difficulty_from(embed: discord.Embed) -> str:
        for field in embed.fields:
            if field.name == "Difficulty" and field.value:
                return str(field.value).strip("`").title()
        return "Medium"


class DailyChallenge(commands.Cog):
    """Official LeetCode daily broadcaster."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.daily_check_task.start()

    async def cog_load(self) -> None:
        self.bot.add_view(LeetCodeSolveView())

    def cog_unload(self) -> None:
        self.daily_check_task.cancel()

    # ── Scheduler ────────────────────────────────────────────────────────────
    @tasks.loop(minutes=1)
    async def daily_check_task(self) -> None:
        if not self.bot.is_ready():
            return
        try:
            rows = await db.fetch_all(
                "SELECT guild_id FROM guild_settings WHERE daily_channel_id IS NOT NULL"
            )
        except Exception:
            logger.exception("Daily config query failed")
            return

        now_utc = datetime.now(timezone.utc)
        for row in rows:
            try:
                await self._tick(row["guild_id"], now_utc)
            except Exception:
                logger.exception("Daily tick failed for guild %s", row["guild_id"])

    @daily_check_task.before_loop
    async def before_daily_check(self) -> None:
        await self.bot.wait_until_ready()

    async def _tick(self, guild_id: int, now_utc: datetime) -> None:
        cfg = await db.get_daily_config(guild_id)
        if not cfg["channel_id"]:
            return

        due, today_key = should_post_daily(
            now_utc, cfg["last_date"], cfg["hour"], cfg["minute"], cfg["utc_offset"]
        )
        if not due:
            return

        question = await leetcode.fetch_daily()
        if question is None:
            return  # network hiccup — retry next minute; date not yet marked

        if await self._deliver(guild_id, cfg["channel_id"], question):
            await db.set_guild_setting(guild_id, "daily_last_date", today_key)

    async def _deliver(self, guild_id: int, channel_id: int, question: dict) -> bool:
        guild = self.bot.get_guild(guild_id)
        channel = guild.get_channel(channel_id) if guild else None
        if guild is None or channel is None:
            return False

        embed = daily_embed(guild, question)

        # Forum channels get a fresh thread per daily problem.
        if isinstance(channel, discord.ForumChannel):
            try:
                kwargs = {}
                tags = list(getattr(channel, "available_tags", []) or [])
                if tags:
                    kwargs["applied_tags"] = tags[:1]
                await channel.create_thread(
                    name=f"{question['question_id']}. {question['title']}"[:100],
                    embed=embed,
                    view=LeetCodeSolveView(),
                    reason="DevMate daily LeetCode challenge",
                    **kwargs,
                )
                return True
            except discord.HTTPException as err:
                logger.warning("Forum post failed in %s: %s", channel, err)
                return False

        if not isinstance(channel, discord.TextChannel):
            return False
        try:
            await channel.send(embed=embed, view=LeetCodeSolveView())
            return True
        except discord.Forbidden:
            logger.warning("Missing permissions to post daily in #%s", channel)
            return False

    # ── Commands ─────────────────────────────────────────────────────────────
    group = app_commands.Group(name="daily", description="Automatic daily LeetCode challenge broadcasts.")

    @group.command(name="set", description="Schedule the daily LeetCode post in a channel.")
    @app_commands.describe(
        channel="Text or forum channel to post in (defaults to current)",
        time="Local post time as HH:MM (default 08:00)",
        utc_offset="Your UTC offset in hours, e.g. 5 for UTC+5, -6 for UTC-6",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def daily_set(
        self,
        interaction: discord.Interaction,
        time: Optional[str] = "08:00",
        utc_offset: Optional[int] = 0,
        channel: Optional[discord.abc.GuildChannel] = None,
    ) -> None:
        """Configure the per-server broadcast."""
        if not interaction.guild:
            return

        target = channel or interaction.channel
        if not isinstance(target, (discord.TextChannel, discord.ForumChannel)):
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Unsupported Channel",
                    "Pick a **text** or **forum** channel for the daily post.",
                ),
                ephemeral=True,
            )
            return

        hour, minute = 8, 0
        if time:
            parts = str(time).strip().split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts):
                await interaction.response.send_message(
                    embed=ui_kit.error_embed("Invalid Time", "Use 24-hour HH:MM format — e.g. `08:30` or `21:00`."),
                    ephemeral=True,
                )
                return
            hour, minute = int(parts[0]), int(parts[1])
            if hour > 23 or minute > 59:
                await interaction.response.send_message(
                    embed=ui_kit.error_embed("Invalid Time", "Hours 0–23, minutes 0–59."),
                    ephemeral=True,
                )
                return

        offset = max(-12, min(14, int(utc_offset or 0)))

        await db.set_guild_setting(interaction.guild.id, "daily_channel_id", target.id)
        await db.set_guild_setting(interaction.guild.id, "daily_hour", hour)
        await db.set_guild_setting(interaction.guild.id, "daily_minute", minute)
        await db.set_guild_setting(interaction.guild.id, "daily_utc_offset", offset)

        sign = "+" if offset >= 0 else "−"
        e = ui_kit.success_embed(
            "Daily Challenge Scheduled 🗓️",
            (
                f"**Channel:** {target.mention}\n"
                f"**Local time:** `{hour:02d}:{minute:02d}` (UTC{sign}{abs(offset)})\n"
                f"**Source:** official LeetCode daily problem\n\n"
                f"*Preview coming right up…*"
            ),
            guild=interaction.guild,
        )
        await interaction.response.send_message(embed=e)

        question = await leetcode.fetch_daily()
        if question is not None:
            preview = daily_embed(interaction.guild, question)
            preview.set_footer(text=f"Preview • posts daily at {hour:02d}:{minute:02d} local")
            try:
                await interaction.followup.send(embed=preview)
            except discord.HTTPException:
                pass

    @group.command(name="remove", description="Stop the daily LeetCode broadcast.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def daily_remove(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        await db.set_guild_setting(interaction.guild.id, "daily_channel_id", None)
        await interaction.response.send_message(
            embed=ui_kit.info_embed("Daily Broadcast Stopped"), ephemeral=True
        )

    @group.command(name="preview", description="Post today's LeetCode problem right now (doesn't affect schedule).")
    @app_commands.guild_only()
    async def daily_preview(self, interaction: discord.Interaction) -> None:
        """Immediate one-off post."""
        if not interaction.guild or not isinstance(interaction.channel, (discord.TextChannel, discord.ForumChannel)):
            return
        await interaction.response.defer()
        question = await leetcode.fetch_daily()
        if question is None:
            await interaction.followup.send(
                embed=ui_kit.error_embed("LeetCode Unreachable", "Couldn't fetch today's problem — try again shortly."),
            )
            return
        await self._deliver(interaction.guild.id, interaction.channel.id, question)
        await interaction.followup.send(
            embed=ui_kit.success_embed("Preview Posted"), ephemeral=True
        )

    @group.command(name="status", description="Show the current daily broadcast configuration.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def daily_status(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        cfg = await db.get_daily_config(interaction.guild.id)
        if not cfg["channel_id"]:
            await interaction.response.send_message(
                embed=ui_kit.info_embed(
                    "🗓️ No Daily Board",
                    "Set one up with `/daily set`.",
                ),
                ephemeral=True,
            )
            return

        offset = cfg["utc_offset"]
        sign = "+" if offset >= 0 else "−"
        next_local_target = (
            datetime.now(timezone.utc).replace(hour=cfg["hour"], minute=cfg["minute"])
        )
        e = ui_kit.info_embed(
            "🗓️ Daily LeetCode Broadcast",
            (
                f"**Channel:** <#{cfg['channel_id']}>\n"
                f"**Time:** `{cfg['hour']:02d}:{cfg['minute']:02d}` local "
                f"(UTC{sign}{abs(offset)}) → ~<t:{int(next_local_target.timestamp())}:t>\n"
                f"**Last posted:** {cfg['last_date'] or 'never'}"
            ),
            guild=interaction.guild,
        )
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register DailyChallenge cog."""
    await bot.add_cog(DailyChallenge(bot))
