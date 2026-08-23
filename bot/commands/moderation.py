"""
DevMate — Moderation & Command Center.

Provides enterprise-grade moderation slash commands:
/ban, /unban, /kick, /timeout, /warn, /warnings, /clearwarnings,
/lock, /unlock, /lockdown, /unlockdown, /nick, /role all,
/channel clear, /channel recreate.
"""

from datetime import datetime, timedelta, timezone
import json
import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.views import ConfirmView

logger = logging.getLogger("devmate.moderation")

# Standard styling colors
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)  # Emerald green
COLOR_WARNING = discord.Color.from_rgb(241, 196, 15)  # Amber
COLOR_DANGER = discord.Color.from_rgb(231, 76, 60)    # Crimson red
COLOR_INFO = discord.Color.from_rgb(52, 152, 219)     # Sky blue


class Moderation(commands.Cog):
    """Enterprise Moderation and Channel Control Cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. /ban ─────────────────────────────────────────────────────────────
    @app_commands.command(name="ban", description="Ban a member from the server with logged reason.")
    @app_commands.describe(
        member="The member to ban",
        delete_messages_days="Days of message history to delete (0 to 7)",
        reason="Reason for the ban action",
    )
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        delete_messages_days: Optional[int] = 0,
        reason: Optional[str] = "No reason provided",
    ) -> None:
        """Ban a member and optionally purge recent messages."""
        if not interaction.guild:
            return

        if member.top_role >= interaction.user.top_role and interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Hierarchy Block",
                    "You cannot ban a member with an equal or higher role than yourself.",
                ),
                ephemeral=True,
            )
            return

        delete_secs = max(0, min(7, delete_messages_days or 0)) * 86400
        purge_note = f"**History Purge:** {delete_messages_days or 0} day(s)\n" if (delete_messages_days or 0) else ""

        confirm = ui_kit.warning_embed(
            f"Ban {member.display_name}?",
            (
                f"**Target:** {member.mention} (`{member.id}`)\n"
                f"**Reason:** {reason}\n{purge_note}\n"
                "This action is logged and reversible via `/unban`."
            ),
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=confirm, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return

        await member.ban(delete_message_seconds=delete_secs, reason=f"By {interaction.user}: {reason}")
        await db.track_event(interaction.guild.id, "mod_ban", f"Banned {member} by {interaction.user}")

        embed = discord.Embed(
            title="🔨 Member Banned",
            description=f"**Target:** {member.mention} (`{member.id}`)\n**Moderator:** {interaction.user.mention}\n**Reason:** {reason}",
            color=ui_kit.COLOR_DANGER,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        ui_kit.brand_footer(embed, interaction.guild)
        await interaction.followup.send(embed=embed)

    # ── 2. /unban ───────────────────────────────────────────────────────────
    @app_commands.command(name="unban", description="Restore server access for a previously banned user ID.")
    @app_commands.describe(user_id="The Discord user ID to unban", reason="Reason for unbanning")
    @app_commands.checks.has_permissions(ban_members=True)
    async def unban(
        self,
        interaction: discord.Interaction,
        user_id: str,
        reason: Optional[str] = "No reason provided",
    ) -> None:
        """Unban a user by their user ID."""
        if not interaction.guild:
            return

        try:
            uid = int(user_id.strip())
            user = await self.bot.fetch_user(uid)
            await interaction.guild.unban(user, reason=f"By {interaction.user}: {reason}")
            await db.track_event(interaction.guild.id, "mod_unban", f"Unbanned {user} by {interaction.user}")

            embed = discord.Embed(
                title="🔓 Member Unbanned",
                description=f"**User:** {user.mention} (`{user.id}`)\n**Moderator:** {interaction.user.mention}\n**Reason:** {reason}",
                color=COLOR_SUCCESS,
                timestamp=discord.utils.utcnow(),
            )
            await interaction.response.send_message(embed=embed)
        except (ValueError, discord.NotFound):
            await interaction.response.send_message(f"❌ User ID `{user_id}` not found in ban list.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Failed to unban user: {e}", ephemeral=True)

    # ── 3. /kick ────────────────────────────────────────────────────────────
    @app_commands.command(name="kick", description="Remove a member from the server.")
    @app_commands.describe(member="The member to kick", reason="Reason for kicking")
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: Optional[str] = "No reason provided",
    ) -> None:
        """Kick a member from the server."""
        if not interaction.guild:
            return

        if member.top_role >= interaction.user.top_role and interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Hierarchy Block",
                    "You cannot kick a member with an equal or higher role than yourself.",
                ),
                ephemeral=True,
            )
            return

        confirm = ui_kit.warning_embed(
            f"Kick {member.display_name}?",
            f"**Target:** {member.mention} (`{member.id}`)\n**Reason:** {reason}\n\nThey can rejoin with a new invite.",
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=confirm, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return

        await member.kick(reason=f"By {interaction.user}: {reason}")
        await db.track_event(interaction.guild.id, "mod_kick", f"Kicked {member} by {interaction.user}")

        embed = discord.Embed(
            title="👢 Member Kicked",
            description=f"**Target:** {member.mention} (`{member.id}`)\n**Moderator:** {interaction.user.mention}\n**Reason:** {reason}",
            color=ui_kit.COLOR_WARNING,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        ui_kit.brand_footer(embed, interaction.guild)
        await interaction.followup.send(embed=embed)

    # ── 4. /timeout ─────────────────────────────────────────────────────────
    @app_commands.command(name="timeout", description="Temporarily mute / timeout a member.")
    @app_commands.describe(
        member="The member to timeout",
        duration_minutes="Duration in minutes (e.g. 5, 60, 1440)",
        reason="Reason for timeout",
    )
    @app_commands.checks.has_permissions(moderate_members=True)
    async def timeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration_minutes: int,
        reason: Optional[str] = "No reason provided",
    ) -> None:
        """Timeout a member for specified minutes."""
        if not interaction.guild:
            return

        if duration_minutes <= 0 or duration_minutes > 40320:  # Max 28 days
            await interaction.response.send_message("❌ Duration must be between 1 minute and 28 days (40320 mins).", ephemeral=True)
            return

        delta = timedelta(minutes=duration_minutes)
        await member.timeout(delta, reason=f"By {interaction.user}: {reason}")
        await db.track_event(interaction.guild.id, "mod_timeout", f"Timeout {member} for {duration_minutes}m")

        embed = discord.Embed(
            title="⏳ Member Timed Out",
            description=(
                f"**Target:** {member.mention} (`{member.id}`)\n"
                f"**Duration:** {duration_minutes} minute(s)\n"
                f"**Moderator:** {interaction.user.mention}\n"
                f"**Reason:** {reason}"
            ),
            color=COLOR_WARNING,
            timestamp=discord.utils.utcnow(),
        )
        await interaction.response.send_message(embed=embed)

    # ── 5. /warn ────────────────────────────────────────────────────────────
    @app_commands.command(name="warn", description="Issue a persistent warning to a member.")
    @app_commands.describe(member="The member to warn", reason="Reason for warning")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str,
    ) -> None:
        """Issue and record a warning in the database."""
        if not interaction.guild:
            return

        warn_id = await db.add_warning(interaction.guild.id, member.id, interaction.user.id, reason)
        all_warnings = await db.get_warnings(interaction.guild.id, member.id)

        embed = discord.Embed(
            title="⚠️ Warning Issued",
            description=(
                f"**Target:** {member.mention} (`{member.id}`)\n"
                f"**Warning ID:** `#{warn_id}`\n"
                f"**Total Warnings:** `{len(all_warnings)}`\n"
                f"**Moderator:** {interaction.user.mention}\n"
                f"**Reason:** {reason}"
            ),
            color=COLOR_WARNING,
            timestamp=discord.utils.utcnow(),
        )
        await interaction.response.send_message(embed=embed)

    # ── 6. /warnings ────────────────────────────────────────────────────────
    @app_commands.command(name="warnings", description="Review a member's active warning history.")
    @app_commands.describe(member="The member whose warnings to inspect")
    async def warnings(self, interaction: discord.Interaction, member: discord.Member) -> None:
        """Display all warnings for a user."""
        if not interaction.guild:
            return

        warn_list = await db.get_warnings(interaction.guild.id, member.id)
        if not warn_list:
            await interaction.response.send_message(f"✅ {member.mention} has 0 recorded warnings.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"📋 Warning History for {member.display_name}",
            description=f"Total recorded infractions: **{len(warn_list)}**",
            color=COLOR_INFO,
        )
        for w in warn_list[:10]:
            mod = interaction.guild.get_member(w["moderator_id"])
            mod_tag = mod.mention if mod else f"ID {w['moderator_id']}"
            embed.add_field(
                name=f"Warning #{w['id']} • {w['timestamp'][:10]}",
                value=f"**Reason:** {w['reason']}\n**Mod:** {mod_tag}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    # ── 7. /clearwarnings ───────────────────────────────────────────────────
    @app_commands.command(name="clearwarnings", description="Remove a specific warning or clear all warnings.")
    @app_commands.describe(member="The member", warning_id="Specific warning ID to delete (leave blank to clear all)")
    @app_commands.checks.has_permissions(administrator=True)
    async def clearwarnings(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        warning_id: Optional[int] = None,
    ) -> None:
        """Clear one or all warnings for a user."""
        if not interaction.guild:
            return

        deleted_count = await db.clear_warnings(interaction.guild.id, member.id, warning_id)
        if warning_id:
            await interaction.response.send_message(f"✅ Cleared warning `#{warning_id}` for {member.mention}.")
        else:
            await interaction.response.send_message(f"✅ Cleared all `{deleted_count}` warnings for {member.mention}.")

    # ── 8. /lock & /unlock ──────────────────────────────────────────────────
    @app_commands.command(name="lock", description="Lock a channel to prevent regular members from sending messages.")
    @app_commands.describe(channel="Channel to lock (defaults to current channel)")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def lock(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None) -> None:
        """Lock channel send permissions for @everyone."""
        if not interaction.guild:
            return

        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            await interaction.response.send_message("❌ Target must be a text channel.", ephemeral=True)
            return

        current_overwrite = target_ch.overwrites_for(interaction.guild.default_role)
        current_overwrite.send_messages = False
        await target_ch.set_permissions(interaction.guild.default_role, overwrite=current_overwrite, reason=f"Locked by {interaction.user}")

        embed = discord.Embed(
            title="🔒 Channel Locked",
            description=f"{target_ch.mention} has been locked by {interaction.user.mention}.",
            color=COLOR_DANGER,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="unlock", description="Unlock a channel and restore regular send permissions.")
    @app_commands.describe(channel="Channel to unlock (defaults to current channel)")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def unlock(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None) -> None:
        """Unlock channel send permissions for @everyone."""
        if not interaction.guild:
            return

        target_ch = channel or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            await interaction.response.send_message("❌ Target must be a text channel.", ephemeral=True)
            return

        current_overwrite = target_ch.overwrites_for(interaction.guild.default_role)
        current_overwrite.send_messages = None  # Reset to neutral / inherit
        await target_ch.set_permissions(interaction.guild.default_role, overwrite=current_overwrite, reason=f"Unlocked by {interaction.user}")

        embed = discord.Embed(
            title="🔓 Channel Unlocked",
            description=f"{target_ch.mention} has been unlocked by {interaction.user.mention}.",
            color=COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)

    # ── 9. /lockdown & /unlockdown ───────────────────────────────────────────
    @app_commands.command(name="lockdown", description="Lock down all text channels during a raid or server emergency.")
    @app_commands.describe(reason="Reason for server lockdown")
    @app_commands.checks.has_permissions(administrator=True)
    async def lockdown(self, interaction: discord.Interaction, reason: Optional[str] = "Server emergency") -> None:
        """Lock all text channels across the server."""
        if not interaction.guild:
            return

        confirm = ui_kit.warning_embed(
            "🚨 Initiate Server Lockdown?",
            f"This locks **every text channel** ({len(interaction.guild.text_channels)} channels).\n"
            f"**Reason:** {reason}\n\nMembers will be unable to type anywhere until `/unlockdown`.",
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=confirm, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return

        await interaction.followup.send("⏳ Locking down…", ephemeral=True)
        locked_count = 0
        for ch in interaction.guild.text_channels:
            try:
                ov = ch.overwrites_for(interaction.guild.default_role)
                if ov.send_messages is not False:
                    ov.send_messages = False
                    await ch.set_permissions(interaction.guild.default_role, overwrite=ov, reason=f"Emergency Lockdown: {reason}")
                    locked_count += 1
            except Exception:
                continue

        embed = discord.Embed(
            title="🚨 SERVER LOCKDOWN INITIATED",
            description=f"Locked **{locked_count}** channel(s).\n**Reason:** {reason}\n**Initiated by:** {interaction.user.mention}",
            color=ui_kit.COLOR_DANGER,
        )
        ui_kit.brand_footer(embed, interaction.guild)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="unlockdown", description="Restore channel permissions after a lockdown.")
    @app_commands.checks.has_permissions(administrator=True)
    async def unlockdown(self, interaction: discord.Interaction) -> None:
        """Unlock all text channels across the server."""
        if not interaction.guild:
            return

        await interaction.response.defer()
        unlocked_count = 0
        for ch in interaction.guild.text_channels:
            try:
                ov = ch.overwrites_for(interaction.guild.default_role)
                if ov.send_messages is False:
                    ov.send_messages = None
                    await ch.set_permissions(interaction.guild.default_role, overwrite=ov, reason="Emergency Lockdown Lifted")
                    unlocked_count += 1
            except Exception:
                continue

        embed = discord.Embed(
            title="✅ SERVER LOCKDOWN LIFTED",
            description=f"Unlocked **{unlocked_count}** channel(s).\n**Lifted by:** {interaction.user.mention}",
            color=COLOR_SUCCESS,
        )
        await interaction.followup.send(embed=embed)

    # ── 10. /nick ────────────────────────────────────────────────────────────
    @app_commands.command(name="nick", description="Change or reset a member's server nickname.")
    @app_commands.describe(member="Target member", new_nickname="New nickname (leave blank to reset)")
    @app_commands.checks.has_permissions(manage_nicknames=True)
    async def nick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        new_nickname: Optional[str] = None,
    ) -> None:
        """Change or clear member nickname."""
        old_name = member.display_name
        await member.edit(nick=new_nickname, reason=f"Changed by {interaction.user}")
        if new_nickname:
            await interaction.response.send_message(f"✅ Changed nickname of {member.mention} from `{old_name}` → `{new_nickname}`.")
        else:
            await interaction.response.send_message(f"✅ Reset nickname for {member.mention}.")

    # ── 11. /role all ────────────────────────────────────────────────────────
    @app_commands.command(name="role_all", description="Assign a selected role to all eligible server members.")
    @app_commands.describe(role="The role to assign to every member")
    @app_commands.checks.has_permissions(administrator=True)
    async def role_all(self, interaction: discord.Interaction, role: discord.Role) -> None:
        """Assign role to all server members safely."""
        if not interaction.guild:
            return

        if role >= interaction.guild.me.top_role:
            await interaction.response.send_message("❌ The selected role is higher than the bot's highest role.", ephemeral=True)
            return

        await interaction.response.send_message(f"⏳ Starting bulk assignment of role {role.mention}...")
        assigned = 0
        for m in interaction.guild.members:
            if not m.bot and role not in m.roles:
                try:
                    await m.add_roles(role, reason=f"Bulk role assignment by {interaction.user}")
                    assigned += 1
                except Exception:
                    continue

        await interaction.followup.send(f"✅ Finished! Assigned {role.mention} to **{assigned}** members.")

    # ── 12. /channel clear & recreate ────────────────────────────────────────
    @app_commands.command(name="channel_clear", description="Clear messages from a selected channel with summary.")
    @app_commands.describe(amount="Number of messages to delete (1 to 100)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def channel_clear(self, interaction: discord.Interaction, amount: int) -> None:
        """Bulk purge messages in the channel."""
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("❌ Can only clear text channels.", ephemeral=True)
            return

        if amount < 1 or amount > 100:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Invalid Amount", "Pick a number between 1 and 100."),
                ephemeral=True,
            )
            return

        confirm = ui_kit.warning_embed(
            f"Purge {amount} message(s)?",
            f"This permanently deletes the latest **{amount}** messages in {interaction.channel.mention}.",
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=confirm, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return

        deleted = await interaction.channel.purge(limit=amount)  # type: ignore[union-attr]
        await interaction.followup.send(
            embed=ui_kit.success_embed(
                "Channel Purged",
                f"Deleted **{len(deleted)}** message(s) from {interaction.channel.mention}.",
            ),
            ephemeral=True,
        )

    @app_commands.command(name="channel_recreate", description="Clone and replace channel with clean settings & permissions.")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def channel_recreate(self, interaction: discord.Interaction) -> None:
        """Clone and recreate current channel cleanly."""
        ch = interaction.channel
        if not isinstance(ch, discord.TextChannel) or not interaction.guild:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Text Channels Only"),
                ephemeral=True,
            )
            return

        confirm = ui_kit.warning_embed(
            f"Recreate #{ch.name}?",
            "This **deletes the current channel** and replaces it with a fresh clone "
            "(clean permissions, no message history).",
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=confirm, view=view, ephemeral=True)
        await view.wait()
        if not view.confirmed:
            return

        new_ch = await ch.clone(reason=f"Recreated by {interaction.user}")
        await ch.delete(reason=f"Recreated by {interaction.user}")
        e = ui_kit.success_embed(
            "Channel Recreated",
            f"Fresh start ready in {new_ch.mention}!",
            guild=interaction.guild,
        )
        await new_ch.send(embed=e)


async def setup(bot: commands.Bot) -> None:
    """Register Moderation cog."""
    await bot.add_cog(Moderation(bot))
