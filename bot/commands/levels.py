"""
DevMate — Levels, Leaderboard, Badges & Server Stats.

- /rank — progress card with streak + badges
- /leaderboard — paginated XP rankings
- /givexp — admin XP grants
- /levelrole add|remove|list — role rewards per level
- /badge give|revoke|list
- /statchannel add|remove — auto-updating member counters
- /serverinfo — server overview card
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.progression import BADGES, xp_into_level

logger = logging.getLogger("devmate.levels")

MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
STAT_FORMATS = {
    "members": ("👥", "Members", lambda g: g.member_count or 0),
    "boosts": ("🚀", "Boosts", lambda g: g.premium_subscription_count or 0),
    "roles": ("🏷️", "Roles", lambda g: len(g.roles) - 1),
}


class Levels(commands.Cog):
    """Progression systems and server statistics."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._last_stat_rename: dict = {}  # channel_id -> ts (600s throttle)
        self.stat_refresh_task.start()

    def cog_unload(self) -> None:
        self.stat_refresh_task.cancel()

    # ── /rank ────────────────────────────────────────────────────────────────
    @app_commands.command(name="rank", description="Show your (or a member's) level card.")
    @app_commands.describe(member="Member to inspect (defaults to you)")
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, member: Optional[discord.Member] = None) -> None:
        if not interaction.guild:
            return
        target = member or interaction.user

        row = await db.get_member_xp(interaction.guild.id, target.id)
        position = await db.xp_rank(interaction.guild.id, target.id)
        into, needed = xp_into_level(row["xp"])
        pct = int((into / needed) * 100)

        bar_len = 14
        filled = round((into / needed) * bar_len)
        bar = "▰" * filled + "▱" * (bar_len - filled)

        badges = await db.get_badges(interaction.guild.id, target.id)
        badge_line = " ".join(BADGES.get(b["badge_key"], ("🏅",))[0] for b in badges) or "*No badges yet — stay active!*"

        e = ui_kit.info_embed(
            f"📈 Level Card — {target.display_name}",
            (
                f"**Level:** `{row['level']}` • **Total XP:** `{row['xp']:,}`\n"
                f"**Rank:** #{position} in this server\n\n"
                f"`{bar}`\n`{into:,} / {needed:,} XP` ({pct}%)\n\n"
                f"🔥 **Streak:** `{row['streak']} day(s)` • Best: `{row['best_streak']}`\n"
                f"🏅 **Badges:** {badge_line}"
            ),
            guild=interaction.guild,
        )
        e.set_thumbnail(url=target.display_avatar.url)
        await interaction.response.send_message(embed=e)

    # ── /leaderboard ─────────────────────────────────────────────────────────
    @app_commands.command(name="leaderboard", description="Show the server's XP leaderboard.")
    @app_commands.describe(page="Page number (10 entries per page)")
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction, page: Optional[int] = 1) -> None:
        """Paginated XP rankings."""
        if not interaction.guild:
            return
        page = max(1, page or 1)
        offset = (page - 1) * 10

        rows = await db.top_xp(interaction.guild.id, limit=11, offset=offset)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🏆 Empty Leaderboard", "Nobody has earned XP yet — start chatting!"),
                ephemeral=True,
            )
            return

        lines = []
        for i, row in enumerate(rows[:10], start=offset + 1):
            medal = MEDALS.get(i, f"`#{i}`")
            uid = row["user_id"]
            highlight = " **(you)**" if uid == interaction.user.id else ""
            lines.append(
                f"{medal} <@{uid}>{highlight} — **Lv {row['level']}** • `{row['xp']:,} XP` • 🔥{row['streak']}"
            )

        total_rows = rows[10:] == []  # cheap has-next heuristic
        nav = f"\n\n*Page {page}*"
        if not total_rows:
            nav += " • more below — try `/leaderboard page:" + str(page + 1) + "`"

        e = ui_kit.info_embed(f"🏆 {interaction.guild.name} Leaderboard", "\n".join(lines) + nav, guild=interaction.guild)
        await interaction.response.send_message(embed=e)

    # ── /givexp ──────────────────────────────────────────────────────────────
    @app_commands.command(name="givexp", description="Grant bonus XP to a member (admin).")
    @app_commands.describe(member="Who receives it", amount="XP amount (negative removes)")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def givexp(self, interaction: discord.Interaction, member: discord.Member, amount: int) -> None:
        if not interaction.guild:
            return
        if abs(amount) > 10_000:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Too Much", "Cap is ±10,000 XP per grant."), ephemeral=True
            )
            return
        engagement = interaction.client.get_cog("Engagement")
        if engagement is None:
            await interaction.response.send_message(embed=ui_kit.error_embed("XP Engine Offline"), ephemeral=True)
            return
        await engagement.grant_xp(interaction.guild, member, amount)
        row = await db.get_member_xp(interaction.guild.id, member.id)
        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                "XP Granted",
                f"{member.mention} now has `{row['xp']:,} XP` (Level {row['level']}).",
                guild=interaction.guild,
            )
        )

    # ── Level roles ──────────────────────────────────────────────────────────
    levelrole_group = app_commands.Group(name="levelrole", description="Role rewards for reaching levels.")

    @levelrole_group.command(name="add", description="Grant a role automatically when members reach a level.")
    @app_commands.describe(level="Level required", role="Role to award")
    @app_commands.checks.has_permissions(administrator=True)
    async def levelrole_add(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 200], role: discord.Role) -> None:
        if not interaction.guild:
            return
        if role >= interaction.guild.me.top_role:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Role Too High", "That role is above my highest role."),
                ephemeral=True,
            )
            return
        await db.set_level_role(interaction.guild.id, level, role.id)
        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                "Level Role Saved",
                f"{role.mention} unlocks at **level {level}**.",
                guild=interaction.guild,
            )
        )

    @levelrole_group.command(name="remove", description="Remove a level reward.")
    @app_commands.checks.has_permissions(administrator=True)
    async def levelrole_remove(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 200]) -> None:
        count = await db.delete_level_role(interaction.guild.id, level)
        if count:
            await interaction.response.send_message(embed=ui_kit.success_embed(f"Removed reward for level {level}"))
        else:
            await interaction.response.send_message(embed=ui_kit.error_embed("Nothing There"), ephemeral=True)

    @levelrole_group.command(name="list", description="List all level rewards.")
    async def levelrole_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        rows = await db.get_level_roles(interaction.guild.id)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("No Level Rewards", "Add one with `/levelrole add`."),
                ephemeral=True,
            )
            return
        lines = "\n".join(f"**Level {lvl}** → <@&{rid}>" for lvl, rid in rows)
        await interaction.response.send_message(
            embed=ui_kit.info_embed("🎁 Level Rewards", lines), ephemeral=True
        )

    # ── Badges ───────────────────────────────────────────────────────────────
    badge_group = app_commands.Group(name="badge", description="Manage member badges.")

    @badge_group.command(name="give", description="Award a badge to a member.")
    @app_commands.describe(member="Recipient", badge="Which badge")
    @app_commands.choices(badge=[app_commands.Choice(name=f"{v[0]} {k}", value=k) for k, v in BADGES.items()])
    @app_commands.checks.has_permissions(administrator=True)
    async def badge_give(self, interaction: discord.Interaction, member: discord.Member, badge: app_commands.Choice[str]) -> None:
        if not interaction.guild:
            return
        fresh = await db.award_badge(interaction.guild.id, member.id, badge.value)
        emoji, title = BADGES.get(badge.value, ("🏅", badge.value))
        if fresh:
            await interaction.response.send_message(
                embed=ui_kit.success_embed("Badge Awarded", f"{emoji} **{title}** → {member.mention}")
            )
        else:
            await interaction.response.send_message(
                embed=ui_kit.warning_embed("Already Owned", f"{member.mention} already has that badge."), ephemeral=True
            )

    @badge_group.command(name="revoke", description="Remove a badge from a member.")
    @app_commands.describe(member="Target", badge="Which badge")
    @app_commands.choices(badge=[app_commands.Choice(name=k, value=k) for k in BADGES])
    @app_commands.checks.has_permissions(administrator=True)
    async def badge_revoke(self, interaction: discord.Interaction, member: discord.Member, badge: app_commands.Choice[str]) -> None:
        count = await db.revoke_badge(interaction.guild.id, member.id, badge.value)
        if count:
            await interaction.response.send_message(embed=ui_kit.success_embed("Badge Revoked", f"Removed from {member.mention}."))
        else:
            await interaction.response.send_message(embed=ui_kit.error_embed("Not Held"), ephemeral=True)

    @badge_group.command(name="list", description="Show a member's badges.")
    async def badge_list(self, interaction: discord.Interaction, member: Optional[discord.Member] = None) -> None:
        if not interaction.guild:
            return
        target = member or interaction.user
        held = await db.get_badges(interaction.guild.id, target.id)
        if not held:
            await interaction.response.send_message(
                embed=ui_kit.info_embed(f"🏅 {target.display_name} has no badges yet"), ephemeral=True
            )
            return
        lines = "\n".join(
            f"{BADGES.get(b['badge_key'], ('🏅', b['badge_key']))[0]} "
            f"**{BADGES.get(b['badge_key'], ('', b['badge_key']))[1]}**"
            for b in held
        )
        await interaction.response.send_message(embed=ui_kit.info_embed(f"🏅 {target.display_name}'s Badge Case", lines))

    # ── Stat channels ────────────────────────────────────────────────────────
    statchannel_group = app_commands.Group(name="statchannel", description="Live server-statistic voice counters.")

    @statchannel_group.command(name="add", description="Create an auto-updating stat counter.")
    @app_commands.describe(kind="What should it count?")
    @app_commands.choices(kind=[
        app_commands.Choice(name="👥 Members", value="members"),
        app_commands.Choice(name="🚀 Boosts", value="boosts"),
        app_commands.Choice(name="🏷️ Roles", value="roles"),
    ])
    @app_commands.checks.has_permissions(administrator=True)
    async def statchannel_add(self, interaction: discord.Interaction, kind: app_commands.Choice[str]) -> None:
        """Create a live counter voice channel."""
        if not interaction.guild:
            return
        emoji, label, getter = STAT_FORMATS[kind.value]
        existing = await db.fetch_one(
            "SELECT channel_id FROM stat_channels WHERE guild_id = ? AND kind = ?", (interaction.guild.id, kind.value)
        )
        old_channel = interaction.guild.get_channel(existing["channel_id"]) if existing else None
        if old_channel is not None:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Already Exists",
                    f"A {kind.name} counter already exists: {old_channel.mention}",
                    hint="Remove it first with `/statchannel remove`.",
                ),
                ephemeral=True,
            )
            return

        name = f"{emoji} {label}: {getter(interaction.guild):,}"
        vc = await interaction.guild.create_voice_channel(
            name=name,
            reason=f"DevMate stat counter by {interaction.user}",
        )
        await db.set_stat_channel(interaction.guild.id, kind.value, vc.id)
        self._last_stat_rename[vc.id] = asyncio.get_event_loop().time()
        await interaction.response.send_message(
            embed=ui_kit.success_embed("Counter Created", f"{vc.mention} now shows **{name}** and updates hourly.")
        )

    @statchannel_group.command(name="remove", description="Delete one of this server's stat counters.")
    @app_commands.describe(kind="Which counter to remove")
    @app_commands.choices(kind=[app_commands.Choice(name=v[1], value=k) for k, v in STAT_FORMATS.items()])
    @app_commands.checks.has_permissions(administrator=True)
    async def statchannel_remove(self, interaction: discord.Interaction, kind: app_commands.Choice[str]) -> None:
        if not interaction.guild:
            return
        row = await db.fetch_one(
            "SELECT channel_id FROM stat_channels WHERE guild_id = ? AND kind = ?", (interaction.guild.id, kind.value)
        )
        if not row:
            await interaction.response.send_message(embed=ui_kit.error_embed("No Counter Found"), ephemeral=True)
            return
        ch = interaction.guild.get_channel(row["channel_id"])
        if isinstance(ch, discord.VoiceChannel):
            try:
                await ch.delete(reason=f"Stat counter removed by {interaction.user}")
            except discord.HTTPException:
                pass
        await db.remove_stat_channel(interaction.guild.id, kind.value)
        await interaction.response.send_message(embed=ui_kit.success_embed("Counter Removed"), ephemeral=True)

    @tasks.loop(minutes=60)
    async def stat_refresh_task(self) -> None:
        """Hourly rename sweep for all registered stat channels."""
        for guild in list(self.bot.guilds):
            try:
                for row in await db.get_stat_channels(guild.id):
                    fmt = STAT_FORMATS.get(row["kind"])
                    if not fmt:
                        continue
                    ch = guild.get_channel(row["channel_id"])
                    if not isinstance(ch, discord.VoiceChannel):
                        continue
                    emoji, label, getter = fmt
                    new_name = f"{emoji} {label}: {getter(guild):,}"[:100]
                    last = self._last_stat_rename.get(ch.id, 0)
                    loop_time = asyncio.get_event_loop().time()
                    if loop_time - last < 590:
                        continue
                    if ch.name != new_name:
                        try:
                            await ch.edit(name=new_name, reason="DevMate stat refresh")
                            self._last_stat_rename[ch.id] = loop_time
                        except discord.HTTPException:
                            continue
            except Exception:
                logger.exception("Stat refresh failed for %s", guild.name)

    @stat_refresh_task.before_loop
    async def before_stat_refresh(self) -> None:
        await self.bot.wait_until_ready()

    # ── /serverinfo ──────────────────────────────────────────────────────────
    @app_commands.command(name="serverinfo", description="Overview of this server.")
    @app_commands.guild_only()
    async def serverinfo(self, interaction: discord.Interaction) -> None:
        g = interaction.guild
        if not g:
            return
        created = int(g.created_at.timestamp())
        text_ch = sum(1 for c in g.channels if isinstance(c, discord.TextChannel))
        voice_ch = sum(1 for c in g.channels if isinstance(c, discord.VoiceChannel))
        cats = sum(1 for c in g.channels if isinstance(c, discord.CategoryChannel))
        humans = sum(1 for m in g.members if not m.bot) if g.member_count else "?"

        e = ui_kit.info_embed(f"🏰 {g.name}", "", guild=g)
        if g.icon:
            e.set_thumbnail(url=g.icon.url)
        e.add_field(name="👑 Owner", value=f"<@{g.owner_id}>" if g.owner_id else "?", inline=True)
        e.add_field(name="📅 Created", value=f"<t:{created}:D>", inline=True)
        e.add_field(name="🆔 ID", value=f"`{g.id}`", inline=True)
        e.add_field(name="👥 Members", value=f"**{g.member_count or '?'}** ({humans} humans)" if isinstance(humans, int) else f"**{g.member_count or '?'}**", inline=True)
        e.add_field(name="🚀 Boosts", value=f"**Level {g.premium_tier}** • {g.premium_subscription_count or 0}", inline=True)
        e.add_field(name="💬 Channels", value=f"{text_ch} text • {voice_ch} voice • {cats} categories", inline=True)
        e.add_field(name="🏷️ Roles", value=f"**{len(g.roles) - 1}**", inline=True)
        await interaction.response.send_message(embed=e)


async def setup(bot: commands.Bot) -> None:
    """Register Levels cog."""
    await bot.add_cog(Levels(bot))
