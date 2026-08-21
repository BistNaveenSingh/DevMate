"""
DevMate — Info & Utility Commands.

Provides lookup and safety scanning slash commands:
/memberinfo, /avatar, /banner, /scan_link, /scan_attachment, /botinfo.
"""

import os
import platform
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

import discord
from discord import app_commands
from discord.ext import commands

COLOR_INFO = discord.Color.from_rgb(52, 152, 219)
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)
COLOR_DANGER = discord.Color.from_rgb(231, 76, 60)

# Dangerous extensions & phishing keywords for scanner
SUSPICIOUS_EXTENSIONS = {".exe", ".bat", ".cmd", ".vbs", ".ps1", ".scr", ".jar", ".msi", ".pif"}
SUSPICIOUS_DOMAINS = {"discord-nitro", "steamcomminuty", "free-nitro", "dlscord", "discrod", "gift-discord"}

BOT_START_TIME = time.time()


class InfoUtility(commands.Cog):
    """Information inspection and security scanner tools."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. /memberinfo ───────────────────────────────────────────────────────
    @app_commands.command(name="memberinfo", description="Display full account, server, and role details.")
    @app_commands.describe(member="Member to inspect (defaults to yourself)")
    async def memberinfo(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Inspect a member's profile, roles, permissions, and join dates."""
        target = member or (interaction.user if isinstance(interaction.user, discord.Member) else None)
        if not target or not interaction.guild:
            await interaction.response.send_message("❌ Member not found.", ephemeral=True)
            return

        roles = [r.mention for r in reversed(target.roles) if not r.is_default()]
        roles_display = ", ".join(roles[:15]) if roles else "None"
        if len(roles) > 15:
            roles_display += f" ...and {len(roles) - 15} more"

        created_ts = int(target.created_at.timestamp())
        joined_ts = int(target.joined_at.timestamp()) if target.joined_at else 0

        embed = discord.Embed(
            title=f"👤 Member Info — {target}",
            color=target.color or COLOR_INFO,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="User ID", value=f"`{target.id}`", inline=True)
        embed.add_field(name="Bot Account?", value="Yes" if target.bot else "No", inline=True)
        embed.add_field(name="Nickname", value=target.nick or "None", inline=True)
        embed.add_field(name="Account Created", value=f"<t:{created_ts}:D> (<t:{created_ts}:R>)", inline=False)
        embed.add_field(name="Joined Server", value=f"<t:{joined_ts}:D> (<t:{joined_ts}:R>)" if joined_ts else "Unknown", inline=False)
        embed.add_field(name=f"Roles [{len(roles)}]", value=roles_display, inline=False)
        embed.add_field(name="Top Role", value=target.top_role.mention, inline=True)
        embed.add_field(name="Key Permissions", value="Administrator" if target.guild_permissions.administrator else "Standard Member", inline=True)

        await interaction.response.send_message(embed=embed)

    # ── 2. /avatar ───────────────────────────────────────────────────────────
    @app_commands.command(name="avatar", description="Display a member's avatar at full resolution.")
    @app_commands.describe(member="Member whose avatar to view")
    async def avatar(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Show full resolution member avatar."""
        target = member or interaction.user
        avatar_url = target.display_avatar.url

        embed = discord.Embed(
            title=f"🖼️ Avatar for {target}",
            color=COLOR_INFO,
        )
        embed.set_image(url=avatar_url)
        embed.add_field(name="Direct Link", value=f"[Open Full Image]({avatar_url})")
        await interaction.response.send_message(embed=embed)

    # ── 3. /banner ───────────────────────────────────────────────────────────
    @app_commands.command(name="banner", description="Display a member's Discord profile banner.")
    @app_commands.describe(member="Member whose banner to view")
    async def banner(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Fetch and display member banner."""
        target = member or interaction.user
        # Fetch complete user object to retrieve banner
        user = await self.bot.fetch_user(target.id)

        if user.banner:
            embed = discord.Embed(title=f"🎨 Banner for {user}", color=COLOR_INFO)
            embed.set_image(url=user.banner.url)
            embed.add_field(name="Direct Link", value=f"[Open Full Banner]({user.banner.url})")
            await interaction.response.send_message(embed=embed)
        else:
            await interaction.response.send_message(f"ℹ️ {user.mention} does not have a profile banner set.", ephemeral=True)

    # ── 4. /scan_link ────────────────────────────────────────────────────────
    @app_commands.command(name="scan_link", description="Inspect URLs for suspicious phishing or redirect patterns.")
    @app_commands.describe(url="The link or domain to scan")
    async def scan_link(self, interaction: discord.Interaction, url: str) -> None:
        """Inspect safety of a given URL."""
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        try:
            parsed = urlparse(url)
            domain = (parsed.netloc or "").lower()
        except Exception:
            await interaction.response.send_message("❌ Invalid URL format provided.", ephemeral=True)
            return

        is_suspicious = False
        reasons = []

        for token in SUSPICIOUS_DOMAINS:
            if token in domain:
                is_suspicious = True
                reasons.append(f"Contains flagged domain token: `{token}`")

        # Check for IP address URLs
        if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", domain):
            is_suspicious = True
            reasons.append("Raw IP address URL format detected.")

        embed = discord.Embed(
            title="🔍 Link Safety Scan Result",
            color=COLOR_DANGER if is_suspicious else COLOR_SUCCESS,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Target Domain", value=f"`{domain}`", inline=True)
        embed.add_field(name="Safety Verdict", value="⚠️ **Suspicious / Phishing Threat**" if is_suspicious else "✅ **Clean & Safe**", inline=True)
        if reasons:
            embed.add_field(name="Security Warnings", value="\n".join(f"• {r}" for r in reasons), inline=False)
        embed.set_footer(text=f"Scanned for {interaction.user}")

        await interaction.response.send_message(embed=embed)

    # ── 5. /scan_attachment ──────────────────────────────────────────────────
    @app_commands.command(name="scan_attachment", description="Scan an uploaded file for unsafe executable formats.")
    @app_commands.describe(file="Uploaded attachment to inspect")
    async def scan_attachment(self, interaction: discord.Interaction, file: discord.Attachment) -> None:
        """Scan attachment name, size, and extension for malware risks."""
        filename = file.filename.lower()
        ext = os.path.splitext(filename)[1]

        is_dangerous = ext in SUSPICIOUS_EXTENSIONS
        size_kb = round(file.size / 1024, 2)

        embed = discord.Embed(
            title="🛡️ Attachment Security Scan",
            color=COLOR_DANGER if is_dangerous else COLOR_SUCCESS,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Filename", value=f"`{file.filename}`", inline=True)
        embed.add_field(name="File Size", value=f"{size_kb} KB", inline=True)
        embed.add_field(name="Content Type", value=f"`{file.content_type or 'Unknown'}`", inline=True)
        embed.add_field(
            name="Security Status",
            value="🚨 **High Risk Executable Detected! Do not open.**" if is_dangerous else "✅ **Standard Media/File Attachment**",
            inline=False,
        )

        await interaction.response.send_message(embed=embed)

    # ── 6. /botinfo ──────────────────────────────────────────────────────────
    @app_commands.command(name="botinfo", description="Display bot platform health, memory, and uptime.")
    async def botinfo(self, interaction: discord.Interaction) -> None:
        """Display live health monitor stats for DevMate."""
        uptime_seconds = int(time.time() - BOT_START_TIME)
        uptime_str = str(timedelta(seconds=uptime_seconds))

        total_members = sum(g.member_count or 0 for g in self.bot.guilds)
        ping_ms = round(self.bot.latency * 1000, 2)

        embed = discord.Embed(
            title="⚡ DevMate System Status & Health",
            color=COLOR_INFO,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Bot Uptime", value=f"`{uptime_str}`", inline=True)
        embed.add_field(name="Gateway Latency", value=f"`{ping_ms} ms`", inline=True)
        embed.add_field(name="Python Version", value=f"`{platform.python_version()}`", inline=True)
        embed.add_field(name="Servers Connected", value=f"`{len(self.bot.guilds)}`", inline=True)
        embed.add_field(name="Total Users Reached", value=f"`{total_members}`", inline=True)
        embed.add_field(name="discord.py Version", value=f"`{discord.__version__}`", inline=True)
        embed.set_footer(text="DevMate AI Coding Assistant Platform")

        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    """Register Info & Utility cog."""
    await bot.add_cog(InfoUtility(bot))
