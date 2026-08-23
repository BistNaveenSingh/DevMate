"""
DevMate — Support & Ticketing System.

Features:
- Interactive ticket panel creation (`/ticket_panel`).
- Dynamic private channel provisioning per ticket (staff role + category
  pulled from the /setup wizard when configured).
- Ticket control buttons: Close (with reason), Claim, Transcribe.
- Auto transcript on close, delivered to the audit-log channel.
- Complete open-to-close database auditing.
"""

import io
import logging
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit

logger = logging.getLogger("devmate.tickets")


class CloseReasonModal(discord.ui.Modal):
    """Collect an optional closing reason before archiving."""

    reason = discord.ui.TextInput(
        label="Closing Reason",
        placeholder="e.g. Issue resolved",
        required=False,
        max_length=200,
        style=discord.TextStyle.paragraph,
    )

    def __init__(self, controls: "TicketControls") -> None:
        super().__init__(title="🔒 Close Ticket")
        self.controls = controls

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=ui_kit.success_embed("Closing Ticket…", "Generating transcript and archiving in **5 seconds**."),
        )
        await self.controls.finalize_close(interaction, str(self.reason.value or "No reason provided"))


class TicketControls(discord.ui.View):
    """Control buttons inside an active ticket channel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.primary, emoji="🙋", custom_id="ticket_claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Staff claims the ticket."""
        if not interaction.channel or not isinstance(interaction.user, discord.Member):
            return
        if not (interaction.user.guild_permissions.manage_guild or interaction.user.guild_permissions.administrator):
            settings = await db.get_guild_settings(interaction.guild.id)
            staff_role_id = settings.get("staff_role_id")
            has_staff = staff_role_id and any(r.id == staff_role_id for r in interaction.user.roles)
            if not has_staff:
                await interaction.response.send_message(
                    embed=ui_kit.error_embed("Staff Only", "Only support staff can claim tickets."),
                    ephemeral=True,
                )
                return

        await db.claim_ticket(interaction.channel.id, interaction.user.id)
        button.disabled = True
        button.label = f"Claimed by {interaction.user.display_name}"
        await interaction.response.edit_message(view=self)
        e = ui_kit.info_embed(
            "🙋 Ticket Claimed",
            f"{interaction.user.mention} has claimed this ticket and will assist you shortly.",
            guild=interaction.guild,
        )
        await interaction.channel.send(embed=e)

    @discord.ui.button(label="Transcript", style=discord.ButtonStyle.secondary, emoji="📄", custom_id="ticket_transcript")
    async def transcript(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Generate and export a text transcript of the ticket conversation."""
        if not isinstance(interaction.channel, discord.TextChannel):
            return

        await interaction.response.defer()

        lines = [
            f"=== TRANSCRIPT FOR {interaction.channel.name.upper()} ===",
            f"Exported: {datetime.now(timezone.utc).isoformat()}",
            "",
        ]
        async for msg in interaction.channel.history(limit=500, oldest_first=True):
            ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
            lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {msg.clean_content}")
            for att in msg.attachments:
                lines.append(f"    [Attachment: {att.url}]")

        buffer = io.BytesIO("\n".join(lines).encode("utf-8"))
        file = discord.File(fp=buffer, filename=f"transcript-{interaction.channel.name}.txt")
        await interaction.followup.send(
            embed=ui_kit.success_embed("Transcript Generated", "Full conversation exported above."),
            file=file,
        )

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="ticket_close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Open the close-reason modal."""
        await interaction.response.send_modal(CloseReasonModal(self))

    async def finalize_close(self, interaction: discord.Interaction, reason: str) -> None:
        """Archive the ticket: DB update → transcript → log → delete channel."""
        channel = interaction.channel
        guild = interaction.guild
        if not isinstance(channel, discord.TextChannel) or not guild:
            return

        await db.close_ticket(channel.id)
        ticket = await db.get_ticket_by_channel(channel.id)
        opener_id = ticket.get("user_id") if ticket else None

        # Build transcript
        lines = [
            f"=== TRANSCRIPT FOR {channel.name.upper()} ===",
            f"Closed by: {interaction.user} — Reason: {reason}",
            f"Exported: {datetime.now(timezone.utc).isoformat()}",
            "",
        ]
        async for msg in channel.history(limit=500, oldest_first=True):
            ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
            lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {msg.clean_content}")
            for att in msg.attachments:
                lines.append(f"    [Attachment: {att.url}]")
        buffer = io.BytesIO("\n".join(lines).encode("utf-8"))

        opener_line = f"<@{opener_id}>" if opener_id else "*unknown*"
        archive = discord.Embed(
            title=f"🎫 Ticket Archived — #{channel.name}",
            description=(
                f"**Closed By:** {interaction.user.mention}\n"
                f"**Reason:** {reason}\n"
                f"**Opener:** {opener_line}"
            ),
            color=ui_kit.COLOR_WARNING,
            timestamp=discord.utils.utcnow(),
        )
        ui_kit.brand_footer(archive, guild)

        from bot.events.audit_logger import resolve_log_channel  # lazy import avoids cycles

        log_channel = await resolve_log_channel(guild)

        try:
            if log_channel:
                await log_channel.send(
                    embed=archive, file=discord.File(fp=buffer, filename=f"transcript-{channel.name}.txt")
                )
            elif opener_id:
                opener = guild.get_member(opener_id)
                if opener:
                    buffer.seek(0)
                    await opener.send(
                        embed=ui_kit.success_embed(
                            f"Ticket Closed — {channel.name}",
                            f"Reason: *{reason}*\nYour transcript is attached.",
                        ),
                        file=discord.File(fp=buffer, filename=f"transcript-{channel.name}.txt"),
                    )
        except Exception as err:
            logger.debug("Ticket archive delivery failed: %s", err)

        await discord.utils.sleep_until(discord.utils.utcnow() + discord.utils.timedelta(seconds=5))
        try:
            await channel.delete(reason=f"Ticket closed by {interaction.user} — {reason}")
        except Exception as e:
            logger.error("Failed to delete ticket channel: %s", e)


class TicketOpenButton(discord.ui.View):
    """Public panel button to open a new support ticket."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Open Support Ticket", style=discord.ButtonStyle.primary, emoji="🎫", custom_id="open_ticket_btn")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Create private channel for user support."""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        guild = interaction.guild
        user = interaction.user

        existing = discord.utils.get(guild.text_channels, name=f"ticket-{user.name.lower()[:15]}")
        if existing:
            await interaction.response.send_message(
                embed=ui_kit.warning_embed("Already Open", f"You already have an open ticket: {existing.mention}"),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        settings = await db.get_guild_settings(guild.id)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }

        staff_role = None
        staff_role_id = settings.get("staff_role_id")
        if staff_role_id:
            staff_role = guild.get_role(staff_role_id)
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True
            )

        category = None
        cat_id = settings.get("ticket_category_id")
        if cat_id:
            candidate = guild.get_channel(cat_id)
            if isinstance(candidate, discord.CategoryChannel):
                category = candidate

        channel_name = f"ticket-{user.name.lower()[:15]}"
        try:
            ticket_channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                reason=f"Support ticket created by {user}",
            )
            await db.create_ticket(guild.id, ticket_channel.id, user.id)

            staff_note = (
                f"\n👥 **Staff:** members with {staff_role.mention} can see this channel."
                if staff_role
                else "\n👥 **Staff:** administrators can access this channel."
            )

            welcome_embed = discord.Embed(
                title=f"🎫 Support Ticket — #{ticket_channel.name}",
                description=(
                    f"Hello {user.mention}! Welcome to your private support channel.\n\n"
                    "Please describe your issue, question, or request in detail, "
                    "and a staff member will be with you shortly.\n"
                    f"{staff_note}"
                ),
                color=ui_kit.COLOR_PRIMARY,
                timestamp=discord.utils.utcnow(),
            )
            ui_kit.brand_footer(welcome_embed, guild, text="DevMate Support Desk")

            await ticket_channel.send(content=f"{user.mention}", embed=welcome_embed, view=TicketControls())
            await interaction.followup.send(
                embed=ui_kit.success_embed("Ticket Created", f"Head over to {ticket_channel.mention}."),
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                embed=ui_kit.error_embed(
                    "Missing Permissions",
                    "I couldn't create the private channel.",
                    hint="Grant me **Manage Channels** and place my role above the staff role.",
                ),
                ephemeral=True,
            )
        except Exception as e:
            logger.exception("Failed to create ticket: %s", e)
            await interaction.followup.send(
                embed=ui_kit.error_embed("Ticket Failed", f"Unexpected error: `{e}`"),
                ephemeral=True,
            )


class Tickets(commands.Cog):
    """Support Ticket Management Cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Make public panel buttons persistent across restarts."""
        self.bot.add_view(TicketOpenButton())

    @app_commands.command(name="ticket_panel", description="Deploy an interactive support ticket panel in a channel.")
    @app_commands.describe(
        channel="Channel to post the ticket panel",
        title="Custom panel title",
        description="Custom panel description",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def ticket_panel(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        title: Optional[str] = "🎫 Support & Assistance Hub",
        description: Optional[str] = "Click the button below to create a private one-on-one ticket with our team.",
    ) -> None:
        """Create and send the public ticket panel."""
        if not interaction.guild:
            return

        settings = await db.get_guild_settings(interaction.guild.id)
        staff_role_id = settings.get("staff_role_id")

        e = ui_kit.panel_embed(interaction.guild, title or "Support & Assistance Hub", description or "", emoji="")
        extra = ""
        if staff_role_id:
            extra = f"\n\n🎫 Tickets are handled by <@&{staff_role_id}>."
            e.description = (e.description or "") + extra

        await channel.send(embed=e, view=TicketOpenButton())
        await interaction.response.send_message(
            embed=ui_kit.success_embed("Panel Deployed", f"Live in {channel.mention}!"),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    """Register Tickets cog."""
    await bot.add_cog(Tickets(bot))
