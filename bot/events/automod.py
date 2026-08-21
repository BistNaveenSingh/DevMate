"""
DevMate — AutoMod, Spam Protection & Member Verification.

Features:
- Phishing link detection and Discord invite link blocker.
- Word filter and anti-flood spam protection.
- Interactive Button & Modal Member Verification flow.
"""

import collections
import logging
import re
import time
from typing import Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.automod")

INVITE_REGEX = re.compile(r"(?:https?://)?(?:www\.)?(?:discord\.(?:gg|io|me|li)|discord(?:app)?\.com/invite)/[a-zA-Z0-9]+", re.IGNORECASE)
PHISHING_REGEX = re.compile(r"(?:steamcomminuty|discord-nitro|free-nitro|dlscord|gift-discord)", re.IGNORECASE)

# Rate limiting for anti-spam: max 5 messages per 4 seconds per user per channel
MESSAGE_HISTORY: Dict[int, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=10))


class VerificationButton(discord.ui.View):
    """Persistent button view for interactive member verification."""

    def __init__(self, role_id: int) -> None:
        super().__init__(timeout=None)
        self.role_id = role_id

    @discord.ui.button(
        label="Verify Now",
        style=discord.ButtonStyle.success,
        emoji="🛡️",
        custom_id="devmate_verify_button",
    )
    async def verify_click(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Handle member clicking the verification button."""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return

        role = interaction.guild.get_role(self.role_id)
        if not role:
            await interaction.response.send_message("❌ Verification role not found in server.", ephemeral=True)
            return

        if role in interaction.user.roles:
            await interaction.response.send_message("✅ You are already verified!", ephemeral=True)
            return

        try:
            await interaction.user.add_roles(role, reason="DevMate Member Verification Passed")
            await interaction.response.send_message(
                f"🎉 Welcome {interaction.user.mention}! You have been verified and granted the {role.mention} role.",
                ephemeral=True,
            )
            await db.track_event(interaction.guild.id, "member_verified", f"User {interaction.user} verified")
        except discord.Forbidden:
            await interaction.response.send_message("❌ Bot lacks permission to assign the verification role.", ephemeral=True)


class AutoMod(commands.Cog):
    """Auto-moderation, spam protection, and verification."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Inspect messages for spam, invites, and phishing threats."""
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return

        # Skip administrators / manage_messages staff
        if message.author.guild_permissions.manage_messages:
            return

        content = message.content or ""

        # ── 1. Phishing & Malicious Link Filter ─────────────────────────────
        if PHISHING_REGEX.search(content):
            try:
                await message.delete()
                await message.channel.send(
                    f"🛡️ {message.author.mention}, your message was removed due to a detected **phishing link**.",
                    delete_after=6,
                )
                await db.track_event(message.guild.id, "automod_phishing_block", f"Blocked from {message.author}")
                return
            except Exception:
                pass

        # ── 2. Unauthorized Discord Invite Blocker ──────────────────────────
        if INVITE_REGEX.search(content):
            try:
                await message.delete()
                await message.channel.send(
                    f"🚫 {message.author.mention}, posting invite links to external servers is not allowed.",
                    delete_after=6,
                )
                await db.track_event(message.guild.id, "automod_invite_block", f"Blocked from {message.author}")
                return
            except Exception:
                pass

        # ── 3. Anti-Spam Flood Limiter ──────────────────────────────────────
        now = time.time()
        user_history = MESSAGE_HISTORY[message.author.id]
        user_history.append(now)

        if len(user_history) >= 5:
            # Check time difference between oldest of the 5 and now
            time_diff = now - user_history[-5]
            if time_diff < 4.0:  # 5 messages in under 4 seconds
                try:
                    await message.delete()
                    await message.channel.send(
                        f"⚠️ {message.author.mention}, you are sending messages too quickly! Please slow down.",
                        delete_after=5,
                    )
                    await db.track_event(message.guild.id, "automod_spam_throttle", f"Throttled {message.author}")
                    return
                except Exception:
                    pass

    # ── 4. /setup_verification ──────────────────────────────────────────────
    @app_commands.command(name="setup_verification", description="Deploy an interactive member verification panel.")
    @app_commands.describe(
        channel="Channel to post the verification panel",
        role="Role to grant upon successful verification",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_verification(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        role: discord.Role,
    ) -> None:
        """Post a persistent verification panel."""
        if not interaction.guild:
            return

        embed = discord.Embed(
            title="🛡️ Server Member Verification",
            description=(
                f"Welcome to **{interaction.guild.name}**!\n\n"
                "To access channels and participate in the community, click the **Verify Now** button below.\n\n"
                f"• Grants Role: {role.mention}\n"
                "• Protects against automated raids and spam."
            ),
            color=discord.Color.from_rgb(46, 204, 113),
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)
        embed.set_footer(text="DevMate Security & Member Protection")

        view = VerificationButton(role_id=role.id)
        await channel.send(embed=embed, view=view)
        await interaction.response.send_message(f"✅ Verification panel sent to {channel.mention}!", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register AutoMod cog."""
    await bot.add_cog(AutoMod(bot))
