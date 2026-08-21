"""
DevMate — Support & Ticketing System.

Features:
- Interactive ticket panel creation (`/ticket_panel`).
- Dynamic private channel provisioning per ticket.
- Ticket control buttons: Close, Claim, Transcribe.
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

logger = logging.getLogger("devmate.tickets")

COLOR_PRIMARY = discord.Color.from_rgb(52, 152, 219)
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)
COLOR_DANGER = discord.Color.from_rgb(231, 76, 60)


class TicketControls(discord.ui.View):
    """Control buttons inside an active ticket channel."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Claim Ticket", style=discord.ButtonStyle.primary, emoji="🙋", custom_id="ticket_claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Staff claims the ticket."""
        if not interaction.channel:
            return
        await db.claim_ticket(interaction.channel.id, interaction.user.id)
        button.disabled = True
        button.label = f"Claimed by {interaction.user.display_name}"
        await interaction.response.edit_message(view=self)
        await interaction.channel.send(f"🙋 {interaction.user.mention} has claimed this ticket and will assist you shortly.")

    @discord.ui.button(label="Save Transcript", style=discord.ButtonStyle.secondary, emoji="📄", custom_id="ticket_transcript")
    async def transcript(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Generate and export text transcript of ticket conversation."""
        if not isinstance(interaction.channel, discord.TextChannel):
            return

        await interaction.response.defer()
        lines = [f"=== TRANSCRIPT FOR {interaction.channel.name.upper()} ===", f"Exported: {datetime.now(timezone.utc).isoformat()}", ""]

        async for msg in interaction.channel.history(limit=500, oldest_first=True):
            ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
            lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {msg.clean_content}")
            for att in msg.attachments:
                lines.append(f"    [Attachment: {att.url}]")

        buffer = io.BytesIO("\n".join(lines).encode("utf-8"))
        file = discord.File(fp=buffer, filename=f"transcript-{interaction.channel.name}.txt")
        await interaction.followup.send("📄 **Ticket Transcript Generated:**", file=file)

    @discord.ui.button(label="Close Ticket", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="ticket_close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Close and archive the ticket channel."""
        if not isinstance(interaction.channel, discord.TextChannel) or not interaction.guild:
            return

        await interaction.response.send_message("🔒 Closing ticket in 5 seconds...")
        await db.close_ticket(interaction.channel.id)
        await discord.utils.sleep_until(discord.utils.utcnow() + discord.utils.timedelta(seconds=5))
        try:
            await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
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

        # Check if user already has an active ticket channel in this guild
        existing = discord.utils.get(interaction.guild.text_channels, name=f"ticket-{interaction.user.name.lower()}")
        if existing:
            await interaction.response.send_message(f"⚠️ You already have an open ticket in {existing.mention}!", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        # Overwrites: Only the ticket creator, bot, and administrators can see it
        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            interaction.guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }

        channel_name = f"ticket-{interaction.user.name.lower()[:15]}"
        try:
            ticket_channel = await interaction.guild.create_text_channel(
                name=channel_name,
                overwrites=overwrites,
                reason=f"Support ticket created by {interaction.user}",
            )
            await db.create_ticket(interaction.guild.id, ticket_channel.id, interaction.user.id)

            welcome_embed = discord.Embed(
                title=f"🎫 Support Ticket — #{ticket_channel.name}",
                description=(
                    f"Hello {interaction.user.mention}! Welcome to your private support channel.\n\n"
                    "Please describe your issue, question, or request in detail, and a staff member will be with you shortly.\n\n"
                    "**Staff Controls:** Use the buttons below to claim, transcribe, or close this ticket."
                ),
                color=COLOR_PRIMARY,
                timestamp=discord.utils.utcnow(),
            )
            welcome_embed.set_footer(text="DevMate Support Operations")

            await ticket_channel.send(content=f"{interaction.user.mention}", embed=welcome_embed, view=TicketControls())
            await interaction.followup.send(f"✅ Your ticket has been created: {ticket_channel.mention}", ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send("❌ Bot lacks permissions to create private channels.", ephemeral=True)
        except Exception as e:
            logger.exception("Failed to create ticket: %s", e)
            await interaction.followup.send(f"❌ Failed to create ticket channel: {e}", ephemeral=True)


class Tickets(commands.Cog):
    """Support Ticket Management Cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="ticket_panel", description="Deploy an interactive support ticket panel in a channel.")
    @app_commands.describe(
        channel="Channel to post the ticket panel",
        title="Custom panel title",
        description="Custom panel description",
    )
    @app_commands.checks.has_permissions(administrator=True)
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

        embed = discord.Embed(
            title=title,
            description=description,
            color=COLOR_PRIMARY,
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)
        embed.set_footer(text="DevMate Support Desk")

        await channel.send(embed=embed, view=TicketOpenButton())
        await interaction.response.send_message(f"✅ Ticket panel deployed to {channel.mention}!", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register Tickets cog."""
    await bot.add_cog(Tickets(bot))
