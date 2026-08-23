"""
DevMate — Audit Logger, Snipe Tool & Server Analytics.

Features:
- Deleted & edited message listener for audit logs and /snipe.
- Configurable audit-log channel + farewell channel (via /setup wizard).
- Goodbye farewell cards on member leave.
- Server Analytics overview command (/analytics).
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.audit_logger")


async def resolve_log_channel(guild: discord.Guild) -> Optional[discord.TextChannel]:
    """Audit-log channel chosen in /setup, else None."""
    settings = await db.get_guild_settings(guild.id)
    cid = settings.get("log_channel_id")
    if not cid:
        return None
    ch = guild.get_channel(cid)
    return ch if isinstance(ch, discord.TextChannel) else None


async def resolve_goodbye_channel(guild: discord.Guild) -> Optional[discord.TextChannel]:
    """Farewell channel chosen in /setup, else system channel."""
    settings = await db.get_guild_settings(guild.id)
    cid = settings.get("goodbye_channel_id")
    if cid:
        ch = guild.get_channel(cid)
        if isinstance(ch, discord.TextChannel):
            return ch
    sys_ch = guild.system_channel
    if sys_ch and sys_ch.permissions_for(guild.me).send_messages:
        return sys_ch
    return None


class AuditLogger(commands.Cog):
    """Audit Logging, Message Sniping, and Analytics."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. Message Delete Listener ───────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        """Cache deleted message for /snipe, mirror it into the audit-log channel."""
        if message.author.bot or not message.guild:
            return

        att_urls = [a.url for a in message.attachments]
        avatar_url = message.author.display_avatar.url

        await db.save_sniped_message(
            channel_id=message.channel.id,
            author_id=message.author.id,
            author_name=str(message.author),
            author_avatar=avatar_url,
            content=message.content or "[No text content]",
            attachments=att_urls,
        )
        await db.track_event(message.guild.id, "message_deleted")

        log_channel = await resolve_log_channel(message.guild)
        if log_channel:
            e = discord.Embed(
                title="🗑️ Message Deleted",
                description=message.content or "*[attachments only]*",
                color=ui_kit.COLOR_DANGER,
                timestamp=discord.utils.utcnow(),
            )
            e.set_author(name=str(message.author), icon_url=avatar_url)
            e.add_field(name="Channel", value=f"<#{message.channel.id}>", inline=True)
            if att_urls:
                e.add_field(name="Attachments", value="\n".join(att_urls[:3]), inline=False)
            ui_kit.brand_footer(e, message.guild)
            try:
                await log_channel.send(embed=e)
            except Exception:
                pass

    # ── 2. Member Remove (Goodbye) Listener ──────────────────────────────────
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Log member departure and track join/leave analytics."""
        guild = member.guild
        logger.info("Member left: %s from %s", member, guild.name)
        await db.track_event(guild.id, "member_left", f"Member {member} left")

        channel = await resolve_goodbye_channel(guild)
        if channel:
            e = discord.Embed(
                title=f"👋 Goodbye from {guild.name}",
                description=(
                    f"**{member}** has left the server.\n"
                    f"**Remaining Members:** `{guild.member_count}`"
                ),
                color=discord.Color.dark_grey(),
                timestamp=discord.utils.utcnow(),
            )
            e.set_thumbnail(url=member.display_avatar.url)
            ui_kit.brand_footer(e, guild)
            try:
                await channel.send(embed=e)
            except Exception:
                pass

    # ── 3. /snipe ────────────────────────────────────────────────────────────
    @app_commands.command(name="snipe", description="Recover and view the most recently deleted message in this channel.")
    @app_commands.describe(channel="Channel to snipe (defaults to current)")
    async def snipe(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None) -> None:
        """Display last deleted message."""
        target_ch = channel or interaction.channel
        if not target_ch:
            return

        data = await db.get_sniped_message(target_ch.id)
        if not data:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🎯 Nothing Here", f"No recently deleted messages found in <#{target_ch.id}>."),
                ephemeral=True,
            )
            return

        e = discord.Embed(
            title=f"🎯 Sniped Message in #{target_ch.name}",
            description=data["content"],
            color=ui_kit.COLOR_DANGER,
        )
        e.set_author(name=data["author_name"], icon_url=data.get("author_avatar"))
        if data.get("attachments"):
            e.add_field(name="Attachments", value="\n".join(data["attachments"]), inline=False)
        e.set_footer(text=f"Deleted at {data['deleted_at'][:19]}")
        await interaction.response.send_message(embed=e)

    # ── 4. /analytics ────────────────────────────────────────────────────────
    @app_commands.command(name="analytics", description="Review server activity trends, mod actions, and join statistics.")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def analytics(self, interaction: discord.Interaction) -> None:
        """Display aggregated server statistics."""
        if not interaction.guild:
            return

        summary = await db.get_analytics_summary(interaction.guild.id)
        total_members = interaction.guild.member_count or 0
        total_channels = len(interaction.guild.channels)
        total_roles = len(interaction.guild.roles)

        e = ui_kit.info_embed(
            f"📊 Server Analytics — {interaction.guild.name}",
            "",
            guild=interaction.guild,
        )
        e.timestamp = discord.utils.utcnow()

        e.add_field(name="Total Members", value=f"👥 **{total_members}**", inline=True)
        e.add_field(name="Channels", value=f"💬 **{total_channels}**", inline=True)
        e.add_field(name="Roles", value=f"🏷️ **{total_roles}**", inline=True)

        e.add_field(
            name="🛡️ Moderation Operations",
            value=(
                f"• Bans: `{summary.get('mod_ban', 0)}`\n"
                f"• Kicks: `{summary.get('mod_kick', 0)}`\n"
                f"• Timeouts: `{summary.get('mod_timeout', 0)}`"
            ),
            inline=True,
        )
        automod_total = (
            summary.get("automod_phishing_block", 0)
            + summary.get("automod_invite_block", 0)
            + summary.get("automod_spam_throttle", 0)
        )
        e.add_field(
            name="📈 Community Movement",
            value=(
                f"• Departures: `{summary.get('member_left', 0)}`\n"
                f"• Verified: `{summary.get('member_verified', 0)}`\n"
                f"• AutoMod hits: `{automod_total}`"
            ),
            inline=True,
        )
        e.add_field(
            name="🧹 Housekeeping",
            value=f"• Deleted messages: `{summary.get('message_deleted', 0)}`",
            inline=False,
        )

        await interaction.response.send_message(embed=e)


async def setup(bot: commands.Bot) -> None:
    """Register AuditLogger cog."""
    await bot.add_cog(AuditLogger(bot))
