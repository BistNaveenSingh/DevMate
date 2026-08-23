"""
DevMate — AutoMod, Spam Protection & Member Verification.

Features:
- Phishing link detection and Discord invite link blocker.
- Anti-flood spam protection.
- Per-guild feature toggles + exempt role via the /setup wizard or DB.
- Persistent verification panels that survive bot restarts.
"""

import collections
import logging
import re
import time
from typing import Dict

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.automod")

INVITE_REGEX = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord\.(?:gg|io|me|li)|discord(?:app)?\.com/invite)/[a-zA-Z0-9]+",
    re.IGNORECASE,
)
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
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Verification Unavailable", "The verification role no longer exists."),
                ephemeral=True,
            )
            return

        if role in interaction.user.roles:
            await interaction.response.send_message(
                embed=ui_kit.success_embed("Already Verified", "You're all set — welcome aboard!"),
                ephemeral=True,
            )
            return

        try:
            await interaction.user.add_roles(role, reason="DevMate Member Verification Passed")
            await interaction.response.send_message(
                embed=ui_kit.success_embed(
                    f"Welcome, {interaction.user.display_name}!",
                    f"You're verified — {role.mention} unlocked. Enjoy your stay!",
                ),
                ephemeral=True,
            )
            await db.track_event(interaction.guild.id, "member_verified", f"User {interaction.user} verified")
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Verification Failed",
                    "I couldn't assign the role.",
                    hint="Ask an admin to move my highest role above it and grant **Manage Roles**.",
                ),
                ephemeral=True,
            )


class AutoMod(commands.Cog):
    """Auto-moderation, spam protection, and verification."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._views_registered = False

    async def cog_load(self) -> None:
        """Re-register persistent verification buttons for every configured guild."""
        try:
            rows = await db.fetch_all(
                "SELECT DISTINCT verify_role_id FROM guild_settings WHERE verify_role_id IS NOT NULL"
            )
            for row in rows:
                self.bot.add_view(VerificationButton(role_id=int(row["verify_role_id"])))
            self._views_registered = True
        except Exception:
            logger.exception("Failed to restore verification panels")

    # ── Message screening ────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Inspect messages for spam, invites, and phishing threats."""
        if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
            return

        # Skip administrators / staff
        if message.author.guild_permissions.manage_messages:
            return

        settings = await db.get_guild_settings(message.guild.id)

        exempt_role_id = settings.get("exempt_role_id")
        if exempt_role_id and any(r.id == exempt_role_id for r in message.author.roles):
            return

        content = message.content or ""

        # ── 1. Phishing & Malicious Link Filter ─────────────────────────────
        if settings.get("automod_phishing", 1) and PHISHING_REGEX.search(content):
            try:
                await message.delete()
                await message.channel.send(
                    embed=ui_kit.warning_embed(
                        "Phishing Blocked",
                        f"{message.author.mention}, that message contained a **known phishing pattern** and was removed.",
                    ),
                    delete_after=6,
                )
                await db.track_event(message.guild.id, "automod_phishing_block", f"Blocked from {message.author}")
                return
            except Exception:
                pass

        # ── 2. Unauthorized Discord Invite Blocker ──────────────────────────
        if settings.get("automod_invites", 1) and INVITE_REGEX.search(content):
            try:
                await message.delete()
                await message.channel.send(
                    embed=ui_kit.warning_embed(
                        "Invite Blocked",
                        f"{message.author.mention}, posting links to other servers isn't allowed here.",
                    ),
                    delete_after=6,
                )
                await db.track_event(message.guild.id, "automod_invite_block", f"Blocked from {message.author}")
                return
            except Exception:
                pass

        # ── 3. Anti-Spam Flood Limiter ──────────────────────────────────────
        if settings.get("automod_spam", 1):
            now = time.time()
            user_history = MESSAGE_HISTORY[message.author.id]
            user_history.append(now)

            if len(user_history) >= 5 and (now - user_history[-5]) < 4.0:
                try:
                    await message.delete()
                    await message.channel.send(
                        embed=ui_kit.warning_embed(
                            "Slow Down",
                            f"{message.author.mention}, you're sending messages too quickly!",
                        ),
                        delete_after=5,
                    )
                    await db.track_event(message.guild.id, "automod_spam_throttle", f"Throttled {message.author}")
                    return
                except Exception:
                    pass

    # ── /setup_verification ─────────────────────────────────────────────────
    @app_commands.command(name="setup_verification", description="Deploy an interactive member verification panel.")
    @app_commands.describe(
        channel="Channel to post the verification panel",
        role="Role to grant upon successful verification",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup_verification(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        role: discord.Role,
    ) -> None:
        """Post a persistent verification panel and remember it across restarts."""
        if not interaction.guild:
            return

        if role.is_default() or role.managed:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Invalid Role",
                    "Pick a normal server role — not @everyone or a bot/integration role.",
                ),
                ephemeral=True,
            )
            return

        await db.set_guild_setting(interaction.guild.id, "verify_role_id", role.id)
        await db.set_guild_setting(interaction.guild.id, "verify_channel_id", channel.id)

        e = ui_kit.panel_embed(
            interaction.guild,
            "Server Member Verification",
            (
                f"Welcome to **{interaction.guild.name}**!\n\n"
                "To access channels and participate in the community, click the "
                "**Verify Now** button below.\n\n"
                f"• Grants Role: {role.mention}\n"
                "• Protects against automated raids and spam."
            ),
            emoji="🛡️",
        )

        view = VerificationButton(role_id=role.id)
        self.bot.add_view(view)  # ensure this exact instance is persistent too
        await channel.send(embed=e, view=view)
        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                "Verification Panel Live",
                f"Deployed in {channel.mention} — grants {role.mention}.\n"
                "It will now survive restarts automatically.",
            ),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    """Register AutoMod cog."""
    await bot.add_cog(AutoMod(bot))
