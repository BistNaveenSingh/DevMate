"""
DevMate — Audit Logger, Snipe Tool & Server Analytics.

Features:
- Deleted & edited message listener for audit logs and /snipe.
- Goodbye farewell cards on member leave.
- Server Analytics overview command (/analytics).
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.audit_logger")

COLOR_INFO = discord.Color.from_rgb(52, 152, 219)
COLOR_DANGER = discord.Color.from_rgb(231, 76, 60)
COLOR_WARNING = discord.Color.from_rgb(241, 196, 15)


class AuditLogger(commands.Cog):
    """Audit Logging, Message Sniping, and Analytics."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. Message Delete Listener ───────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        """Cache deleted message for /snipe and send to log channel if set."""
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

    # ── 2. Member Remove (Goodbye) Listener ──────────────────────────────────
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Log member departure and track join/leave analytics."""
        guild = member.guild
        logger.info("Member left: %s from %s", member, guild.name)
        await db.track_event(guild.id, "member_left", f"Member {member} left")

        # Fallback goodbye message to system channel if available
        if guild.system_channel and guild.system_channel.permissions_for(guild.me).send_messages:
            embed = discord.Embed(
                title=f"👋 Goodbye from {guild.name}",
                description=f"**{member}** has left the server.\n**Remaining Members:** `{guild.member_count}`",
                color=discord.Color.dark_grey(),
                timestamp=discord.utils.utcnow(),
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            try:
                await guild.system_channel.send(embed=embed)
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
            await interaction.response.send_message("ℹ️ No recently deleted messages found in this channel.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🎯 Sniped Message in #{target_ch.name}",
            description=data["content"],
            color=COLOR_DANGER,
        )
        embed.set_author(name=data["author_name"], icon_url=data.get("author_avatar"))
        if data.get("attachments"):
            embed.add_field(name="Attachments", value="\n".join(data["attachments"]), inline=False)
        embed.set_footer(text=f"Deleted at {data['deleted_at'][:19]}")

        await interaction.response.send_message(embed=embed)

    # ── 4. /analytics ────────────────────────────────────────────────────────
    @app_commands.command(name="analytics", description="Review server activity trends, mod actions, and join statistics.")
    @app_commands.checks.has_permissions(administrator=True)
    async def analytics(self, interaction: discord.Interaction) -> None:
        """Display aggregated server statistics."""
        if not interaction.guild:
            return

        summary = await db.get_analytics_summary(interaction.guild.id)
        total_members = interaction.guild.member_count or 0
        total_channels = len(interaction.guild.channels)
        total_roles = len(interaction.guild.roles)

        embed = discord.Embed(
            title=f"📊 Server Analytics Overview — {interaction.guild.name}",
            color=COLOR_INFO,
            timestamp=discord.utils.utcnow(),
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)

        embed.add_field(name="Total Members", value=f"👥 **{total_members}**", inline=True)
        embed.add_field(name="Channels", value=f"💬 **{total_channels}**", inline=True)
        embed.add_field(name="Roles", value=f"🏷️ **{total_roles}**", inline=True)

        # Activity Breakdown
        bans_count = summary.get("mod_ban", 0)
        kicks_count = summary.get("mod_kick", 0)
        timeouts_count = summary.get("mod_timeout", 0)
        leaves_count = summary.get("member_left", 0)
        verified_count = summary.get("member_verified", 0)

        embed.add_field(
            name="🛡️ Moderation Operations",
            value=f"• Bans: `{bans_count}`\n• Kicks: `{kicks_count}`\n• Timeouts: `{timeouts_count}`",
            inline=True,
        )
        embed.add_field(
            name="📈 Community Movement",
            value=f"• Departures: `{leaves_count}`\n• Members Verified: `{verified_count}`",
            inline=True,
        )

        embed.set_footer(text="DevMate Real-time Analytics Engine")
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    """Register AuditLogger cog."""
    await bot.add_cog(AuditLogger(bot))
