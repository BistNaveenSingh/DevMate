"""
DevMate — Community Systems.

Provides:
- Giveaways Engine (/giveaway_start, /giveaway_reroll) with interactive entry buttons.
- Database-backed Vouches & Reputation (/vouch_add, /vouch_list).
- Invite statistics and tracking (/invites).
"""

import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.community")

COLOR_GOLD = discord.Color.from_rgb(241, 196, 15)
COLOR_PRIMARY = discord.Color.from_rgb(52, 152, 219)
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)


class GiveawayButton(discord.ui.View):
    """Interactive entry button for Discord giveaways."""

    def __init__(self, message_id: int) -> None:
        super().__init__(timeout=None)
        self.message_id = message_id

    @discord.ui.button(
        label="Enter Giveaway",
        style=discord.ButtonStyle.success,
        emoji="🎉",
        custom_id="giveaway_enter_btn",
    )
    async def enter(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        """Handle giveaway entry click."""
        success = await db.enter_giveaway(self.message_id, interaction.user.id)
        if success:
            entries = await db.get_giveaway_entries(self.message_id)
            await interaction.response.send_message(
                f"🎉 You have entered the giveaway! (Total Entries: **{len(entries)}**)",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message("ℹ️ You are already entered into this giveaway!", ephemeral=True)


class Community(commands.Cog):
    """Community engagements: Giveaways, Vouches, and Invites."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── 1. Giveaways ─────────────────────────────────────────────────────────
    @app_commands.command(name="giveaway_start", description="Launch an interactive timed giveaway with entry buttons.")
    @app_commands.describe(
        channel="Channel to host the giveaway",
        duration_minutes="Giveaway length in minutes",
        prize="Prize description",
        winners="Number of winners (default 1)",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_start(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        duration_minutes: int,
        prize: str,
        winners: Optional[int] = 1,
    ) -> None:
        """Start a new giveaway."""
        if not interaction.guild:
            return

        end_time = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)
        end_ts = int(end_time.timestamp())

        embed = discord.Embed(
            title="🎉 GIVEAWAY TIME! 🎉",
            description=(
                f"**Prize:** 🎁 **{prize}**\n"
                f"**Winners:** `{winners}`\n"
                f"**Hosted By:** {interaction.user.mention}\n"
                f"**Ends:** <t:{end_ts}:R> (<t:{end_ts}:f>)\n\n"
                "Click the **Enter Giveaway** button below to participate!"
            ),
            color=COLOR_GOLD,
            timestamp=end_time,
        )
        embed.set_footer(text="DevMate Giveaways • Ends at")

        msg = await channel.send(embed=embed)
        view = GiveawayButton(message_id=msg.id)
        await msg.edit(view=view)

        await db.create_giveaway(
            message_id=msg.id,
            guild_id=interaction.guild.id,
            channel_id=channel.id,
            host_id=interaction.user.id,
            prize=prize,
            winners_count=winners or 1,
            end_time=end_time,
        )

        await interaction.response.send_message(f"✅ Giveaway posted to {channel.mention}!", ephemeral=True)

        # Schedule async giveaway end resolution
        self.bot.loop.create_task(self._resolve_giveaway(msg.id, channel.id, duration_minutes * 60, prize, winners or 1, interaction.user.id))

    async def _resolve_giveaway(self, msg_id: int, ch_id: int, delay_secs: int, prize: str, winners_count: int, host_id: int) -> None:
        """Wait until end time and pick winners."""
        await asyncio.sleep(delay_secs)

        ch = self.bot.get_channel(ch_id)
        if not isinstance(ch, discord.TextChannel):
            return

        entries = await db.get_giveaway_entries(msg_id)
        await db.end_giveaway(msg_id)

        if not entries:
            embed = discord.Embed(
                title="🎉 Giveaway Ended — No Winners",
                description=f"**Prize:** {prize}\nNo eligible entries were received.",
                color=discord.Color.dark_grey(),
            )
            await ch.send(embed=embed)
            return

        winners = random.sample(entries, k=min(len(entries), winners_count))
        winners_mentions = ", ".join(f"<@{uid}>" for uid in winners)

        embed = discord.Embed(
            title="🎊 GIVEAWAY WINNER(S) DRAWN! 🎊",
            description=f"**Prize:** 🎁 **{prize}**\n**Winner(s):** {winners_mentions}\n**Total Entries:** `{len(entries)}`",
            color=COLOR_SUCCESS,
        )
        await ch.send(content=f"Congratulations {winners_mentions}!", embed=embed)

    @app_commands.command(name="giveaway_reroll", description="Reroll winners for a past giveaway.")
    @app_commands.describe(message_id="The message ID of the giveaway")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_reroll(self, interaction: discord.Interaction, message_id: str) -> None:
        """Reroll a random winner from entries."""
        try:
            mid = int(message_id.strip())
        except ValueError:
            await interaction.response.send_message("❌ Invalid message ID format.", ephemeral=True)
            return

        entries = await db.get_giveaway_entries(mid)
        if not entries:
            await interaction.response.send_message("❌ No entries found for this giveaway.", ephemeral=True)
            return

        new_winner = random.choice(entries)
        await interaction.response.send_message(
            f"🎉 **New Giveaway Winner Drawn:** <@{new_winner}>! Congratulations!"
        )

    # ── 2. Vouches & Reputation ──────────────────────────────────────────────
    @app_commands.command(name="vouch_add", description="Submit a reputation review for a member.")
    @app_commands.describe(
        member="The member you are vouching for",
        rating="Star rating from 1 to 5",
        comment="Review / feedback comment",
    )
    async def vouch_add(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        rating: int,
        comment: str,
    ) -> None:
        """Add a vouch for a server member."""
        if not interaction.guild:
            return

        if member.id == interaction.user.id:
            await interaction.response.send_message("❌ You cannot vouch for yourself!", ephemeral=True)
            return

        clamped_rating = max(1, min(5, rating))
        vouch_id = await db.add_vouch(interaction.guild.id, member.id, interaction.user.id, clamped_rating, comment)
        stars = "⭐" * clamped_rating

        embed = discord.Embed(
            title="🌟 New Reputation Vouch Added",
            description=f"**Target:** {member.mention}\n**Rating:** {stars} ({clamped_rating}/5)\n**Comment:** {comment}\n**By:** {interaction.user.mention}",
            color=COLOR_GOLD,
        )
        embed.set_footer(text=f"Vouch #{vouch_id}")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="vouch_list", description="Inspect all reputation vouches for a member.")
    @app_commands.describe(member="The member whose reviews to inspect")
    async def vouch_list(self, interaction: discord.Interaction, member: discord.Member) -> None:
        """List reputation reviews for a user."""
        if not interaction.guild:
            return

        vouches = await db.get_vouches(interaction.guild.id, member.id)
        if not vouches:
            await interaction.response.send_message(f"ℹ️ {member.mention} currently has 0 recorded vouches.", ephemeral=True)
            return

        avg_rating = sum(v["rating"] for v in vouches) / len(vouches)
        embed = discord.Embed(
            title=f"⭐ Reputation Profile for {member.display_name}",
            description=f"**Average Rating:** `{avg_rating:.1f}/5.0` ({len(vouches)} reviews)",
            color=COLOR_GOLD,
        )
        for v in vouches[:8]:
            stars = "⭐" * v["rating"]
            embed.add_field(
                name=f"{stars} • By <@{v['author_id']}> ({v['created_at'][:10]})",
                value=f"\"{v['comment']}\"",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    # ── 3. Invites ───────────────────────────────────────────────────────────
    @app_commands.command(name="invites", description="Check invite stats for a member.")
    @app_commands.describe(member="Member to inspect (defaults to yourself)")
    async def invites(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Check user invites count."""
        if not interaction.guild:
            return

        target = member or interaction.user
        try:
            guild_invites = await interaction.guild.invites()
            user_invites = [inv for inv in guild_invites if inv.inviter and inv.inviter.id == target.id]
            total_uses = sum(inv.uses or 0 for inv in user_invites)

            embed = discord.Embed(
                title=f"📨 Invite Stats — {target.display_name}",
                color=COLOR_PRIMARY,
            )
            embed.set_thumbnail(url=target.display_avatar.url)
            embed.add_field(name="Total Invites Created", value=f"`{len(user_invites)}`", inline=True)
            embed.add_field(name="Total Members Joined", value=f"`{total_uses}`", inline=True)

            await interaction.response.send_message(embed=embed)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Bot lacks 'Manage Server' permission to inspect invites.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    """Register Community cog."""
    await bot.add_cog(Community(bot))
