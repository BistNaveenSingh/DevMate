"""
DevMate — Engagement Event Pipeline.

One cog, three listeners:
- on_message: XP grants (60s cooldown) → day streaks → AFK clearing →
  AFK mention auto-replies → level-up announcements + level-role + badge grants.
- on_voice_state_update: voice activity XP (5/min, capped 60 min/session).

Coexists safely with the automod and automation_handlers listeners.
"""

import logging
import random
import time
from datetime import date, datetime, timezone
from typing import Dict, Optional, Tuple

import discord
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.progression import (
    BADGES,
    advance_streak,
    level_from_xp,
    milestone_badges_for_level,
    milestone_badges_for_streak,
)

logger = logging.getLogger("devmate.engagement")

XP_MIN, XP_MAX = 15, 25
XP_COOLDOWN_SECONDS = 60.0
VOICE_XP_PER_MINUTE = 5
VOICE_XP_SESSION_CAP_MINUTES = 60

AFK_NICK_PREFIX = "[AFK] "
MENTION_REPLY_COOLDOWN = 30.0


class Engagement(commands.Cog):
    """XP, streaks, and AFK automation."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._voice_joined: Dict[Tuple[int, int], float] = {}      # (guild,user) -> ts
        self._mention_reply_ts: Dict[Tuple[int, int], float] = {}  # (afk_user, mentioner) -> ts

    # ── Core XP awarding (shared by text & voice paths) ──────────────────────
    async def grant_xp(self, guild: discord.Guild, member: discord.Member, amount: int) -> None:
        """Award XP and handle level-ups, level roles, badges, streaks."""
        row = await db.get_member_xp(guild.id, member.id)
        old_level = row["level"]

        today = datetime.now(timezone.utc).date().isoformat()
        streak, best, _ = advance_streak(row["last_active_day"], today, row["streak"], row["best_streak"])

        new_xp = max(0, row["xp"] + amount)
        new_level = level_from_xp(new_xp)

        new_badges: list = []
        for key in milestone_badges_for_level(new_level):
            if await db.award_badge(guild.id, member.id, key):
                new_badges.append(key)
        for key in milestone_badges_for_streak(streak):
            if await db.award_badge(guild.id, member.id, key):
                new_badges.append(key)

        await db.update_member_xp(
            guild.id,
            member.id,
            xp=new_xp,
            level=new_level,
            streak=streak,
            best_streak=best,
            last_active_day=today,
        )

        leveled_up = new_level > old_level
        if leveled_up:
            await self._announce_level_up(member, old_level, new_level)
            await self._grant_level_roles(guild, member, new_level)

        if new_badges:
            try:
                e = discord.Embed(
                    title="🏅 Badge Unlocked!",
                    description="\n".join(f"{BADGES.get(k, ('🏅', k))[0]} **{BADGES.get(k, ('', k))[1]}**" for k in new_badges),
                    color=ui_kit.COLOR_GOLD,
                )
                await member.send(embed=e)
            except discord.HTTPException:
                pass  # DMs closed — silently skip badge notification

    async def _announce_level_up(self, member: discord.Member, old: int, new: int) -> None:
        channel = getattr(member.guild, "system_channel", None)
        if channel is None:
            return
        e = ui_kit.success_embed(
            "Level Up!",
            f"{member.mention} climbed to **Level {new}** 🎉",
            guild=member.guild,
        )
        try:
            await channel.send(embed=e, delete_after=20)
        except discord.HTTPException:
            pass

    async def _grant_level_roles(self, guild: discord.Guild, member: discord.Member, level: int) -> None:
        role_map = await db.get_level_roles(guild.id)
        targets = [lvl for lvl, _ in role_map if lvl <= level]
        if not targets:
            return
        me = guild.me
        for lvl in targets:
            role_id = next(rid for l, rid in role_map if l == lvl)
            role = guild.get_role(role_id)
            if not role or role in member.roles or role >= me.top_role:
                continue
            try:
                await member.add_roles(role, reason=f"DevMate: reached level {level}")
            except discord.Forbidden:
                logger.warning("Cannot grant level role %s — missing Manage Roles", role.name)

    # ── Text pipeline ────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return

        guild = message.guild
        member = message.author
        now = time.time()

        # 1. Returning from AFK?
        afk_self = await db.fetch_one(
            "SELECT 1 AS x FROM afk_status WHERE guild_id = ? AND user_id = ?", (guild.id, member.id)
        )
        if afk_self:
            await db.clear_afk(guild.id, member.id)
            if member.display_name.startswith(AFK_NICK_PREFIX) and guild.me.guild_permissions.manage_nicknames:
                try:
                    await member.edit(nick=member.display_name[len(AFK_NICK_PREFIX):] or None, reason="Returned from AFK")
                except discord.HTTPException:
                    pass
            e = ui_kit.success_embed("Welcome Back!", f"{member.mention} is no longer AFK.", guild=guild)
            try:
                await message.channel.send(embed=e, delete_after=10)
            except discord.HTTPException:
                pass

        # 2. AFK mention auto-replies (rate-limited per pair)
        mentioned_ids = [u.id for u in message.mentions if not u.bot]
        if mentioned_ids:
            entries = await db.get_afk_entries_for(guild.id, mentioned_ids)
            for entry in entries:
                key = (entry["user_id"], member.id)
                if now - self._mention_reply_ts.get(key, 0.0) < MENTION_REPLY_COOLDOWN:
                    continue
                self._mention_reply_ts[key] = now

                since = entry["since"]
                try:
                    dur = datetime.now(timezone.utc) - datetime.fromisoformat(since)
                    dur_str = f"for **{int(dur.total_seconds() // 3600)}h {(dur.seconds // 60) % 60}m**"
                except ValueError:
                    dur_str = ""
                target_member = guild.get_member(entry["user_id"])
                name = target_member.display_name if target_member else f"<@{entry['user_id']}>"

                e = discord.Embed(
                    title=f"😴 {name} is AFK",
                    description=f"**Reason:** {entry['reason']}\n**Away:** {dur_str}",
                    color=ui_kit.COLOR_WARNING,
                )
                ui_kit.brand_footer(e, guild)
                try:
                    await message.reply(embed=e, mention_author=False, delete_after=30)
                except discord.HTTPException:
                    pass

        # 3. Text XP with cooldown
        last_ts = await db.get_member_last_ts(guild.id, member.id)
        if now - last_ts < XP_COOLDOWN_SECONDS:
            return
        await self.grant_xp(guild, member, random.randint(XP_MIN, XP_MAX))

    # ── Voice pipeline ───────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        if member.bot or not member.guild:
            return
        key = (member.guild.id, member.id)

        joined_voice = after.channel is not None and before.channel is None
        left_voice = before.channel is not None and after.channel is None

        if joined_voice:
            self._voice_joined[key] = time.time()
        elif left_voice:
            joined_at = self._voice_joined.pop(key, None)
            if joined_at is None:
                return
            minutes = min((time.time() - joined_at) / 60.0, VOICE_XP_SESSION_CAP_MINUTES)
            xp_amount = int(minutes * VOICE_XP_PER_MINUTE)
            if xp_amount > 0:
                await self.grant_xp(member.guild, member, xp_amount)


async def setup(bot: commands.Bot) -> None:
    """Register Engagement cog."""
    await bot.add_cog(Engagement(bot))
