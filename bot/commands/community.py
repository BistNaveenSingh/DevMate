"""
DevMate — Community Systems.

Provides:
- Giveaways Engine (/giveaway_start, /giveaway_reroll, /giveaway_end) with
  live entry counters, role requirements, and restart-safe scheduling.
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
from bot.utils import ui_kit

logger = logging.getLogger("devmate.community")


def giveaway_embed(
    guild: discord.Guild,
    prize: str,
    winners: int,
    host_id: int,
    end_ts: int,
    entries: int,
    required_role_id: Optional[int] = None,
) -> discord.Embed:
    """Standard giveaway card shared by start/live-update/restore paths."""
    requirement_line = f"\n**Requirement:** <@&{required_role_id}>" if required_role_id else ""
    desc = (
        f"**Prize:** 🎁 **{prize}**\n"
        f"**Winners:** `{winners}`\n"
        f"**Hosted By:** <@{host_id}>"
        f"{requirement_line}\n"
        f"**Ends:** <t:{end_ts}:R> (<t:{end_ts}:f>)\n\n"
        f"👥 **Entries:** `{entries}`\n\n"
        "Click **Enter Giveaway** below to participate!"
    )
    e = discord.Embed(title="🎉 GIVEAWAY TIME! 🎉", description=desc, color=ui_kit.COLOR_GOLD)
    e.timestamp = datetime.fromtimestamp(end_ts, tz=timezone.utc)
    ui_kit.brand_footer(e, guild, text="DevMate Giveaways • Ends at")
    return e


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
        """Handle giveaway entry click and refresh the public counter."""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return

        giveaway = await db.get_active_giveaway(self.message_id)

        # Role requirement enforcement
        required_role_id = (giveaway or {}).get("required_role_id") if giveaway else None
        if required_role_id:
            role = interaction.guild.get_role(required_role_id)
            if role and role not in interaction.user.roles:
                await interaction.response.send_message(
                    embed=ui_kit.error_embed(
                        "Entry Denied",
                        f"You need {role.mention} to enter this giveaway.",
                    ),
                    ephemeral=True,
                )
                return

        success = await db.enter_giveaway(self.message_id, interaction.user.id)
        if not success:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("Already Entered", "You're in — good luck! 🍀"),
                ephemeral=True,
            )
            return

        entries = await db.get_giveaway_entries(self.message_id)
        await self._refresh_counter(interaction, len(entries))

        await interaction.followup.send(
            embed=ui_kit.success_embed("Entry Confirmed", f"You're in! Total entries: **{len(entries)}**"),
            ephemeral=True,
        )

    async def _refresh_counter(self, interaction: discord.Interaction, count: int) -> None:
        """Live-update the Entries line on the public giveaway card."""
        try:
            message = interaction.message
            if message is None or not message.embeds:
                return
            embed = discord.Embed.from_dict(message.embeds[0].to_dict())
            lines = embed.description.split("\n")
            for i, line in enumerate(lines):
                if line.startswith("👥 **Entries:**"):
                    lines[i] = f"👥 **Entries:** `{count}`"
                    break
            embed.description = "\n".join(lines)
            await message.edit(embed=embed)
        except Exception as err:
            logger.debug("Giveaway counter refresh failed: %s", err)


class Community(commands.Cog):
    """Community engagements: Giveaways, Vouches, and Invites."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._recovery_done = False

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Restore active giveaways after a restart: re-add views + reschedule draws."""
        if self._recovery_done:
            return
        self._recovery_done = True
        try:
            actives = await db.get_all_active_giveaways()
            now = datetime.now(timezone.utc)
            for g in actives:
                try:
                    end_time = datetime.fromisoformat(g["end_time"])
                    channel = self.bot.get_channel(g["channel_id"])
                    if isinstance(channel, discord.TextChannel):
                        try:
                            msg = await channel.fetch_message(g["message_id"])
                            self.bot.add_view(GiveawayButton(msg.id))
                        except Exception:
                            pass
                    remaining = (end_time - now).total_seconds()
                    if remaining > 0:
                        self.bot.loop.create_task(
                            self._resolve_giveaway(
                                g["message_id"], g["channel_id"], int(remaining),
                                g["prize"], g["winners_count"], g["host_id"],
                            )
                        )
                    else:
                        self.bot.loop.create_task(
                            self._resolve_giveaway(g["message_id"], g["channel_id"], 0, g["prize"], g["winners_count"], g["host_id"])
                        )
                except Exception:
                    logger.exception("Giveaway recovery failed for message %s", g.get("message_id"))
            if actives:
                logger.info("Restored %d active giveaway(s)", len(actives))
        except Exception:
            logger.exception("Giveaway recovery pass failed")

    # ── 1. Giveaways ─────────────────────────────────────────────────────────
    @app_commands.command(name="giveaway_start", description="Launch an interactive timed giveaway with entry buttons.")
    @app_commands.describe(
        channel="Channel to host the giveaway",
        duration_minutes="Giveaway length in minutes",
        prize="Prize description",
        winners="Number of winners (default 1)",
        required_role="Optional role members must have to enter",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def giveaway_start(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        duration_minutes: int,
        prize: str,
        winners: Optional[int] = 1,
        required_role: Optional[discord.Role] = None,
    ) -> None:
        """Start a new giveaway."""
        if not interaction.guild:
            return
        if duration_minutes <= 0 or duration_minutes > 60 * 24 * 30:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Invalid Duration", "Pick a length between 1 minute and 30 days."),
                ephemeral=True,
            )
            return

        end_time = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)
        end_ts = int(end_time.timestamp())

        embed = giveaway_embed(
            interaction.guild, prize, winners or 1, interaction.user.id, end_ts,
            entries=0, required_role_id=required_role.id if required_role else None,
        )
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
            required_role_id=required_role.id if required_role else None,
        )

        await interaction.response.send_message(
            embed=ui_kit.success_embed("Giveaway Live", f"Posted in {channel.mention} — ends <t:{end_ts}:R>."),
            ephemeral=True,
        )

        self.bot.loop.create_task(
            self._resolve_giveaway(msg.id, channel.id, duration_minutes * 60, prize, winners or 1, interaction.user.id)
        )

    async def _resolve_giveaway(self, msg_id: int, ch_id: int, delay_secs: int, prize: str, winners_count: int, host_id: int) -> None:
        """Wait until end time and draw winners."""
        if delay_secs > 0:
            await asyncio.sleep(delay_secs)

        ch = self.bot.get_channel(ch_id)
        if not isinstance(ch, discord.TextChannel):
            return

        entries = await db.get_giveaway_entries(msg_id)
        await db.end_giveaway(msg_id)

        if not entries:
            e = discord.Embed(
                title="🎉 Giveaway Ended",
                description=f"**Prize:** {prize}\nNo eligible entries were received. 😢",
                color=discord.Color.dark_grey(),
            )
            ui_kit.brand_footer(e, ch.guild)
            await ch.send(embed=e)
            return

        winners = random.sample(entries, k=min(len(entries), winners_count))
        winners_mentions = ", ".join(f"<@{uid}>" for uid in winners)

        for uid in winners:
            try:
                await db.award_badge(ch.guild.id, uid, "giveaway_winner")
            except Exception:
                pass

        e = ui_kit.success_embed(
            "🎊 GIVEAWAY WINNER(S)! 🎊",
            f"**Prize:** 🎁 **{prize}**\n**Winner(s):** {winners_mentions}\n**Total Entries:** `{len(entries)}`",
            guild=ch.guild,
        )
        await ch.send(content=f"Congratulations {winners_mentions}!", embed=e)

    async def _draw_now(self, interaction: discord.Interaction, mid: int) -> None:
        """Shared early-end logic for /giveaway_end."""
        giveaway = await db.get_active_giveaway(mid)
        if not giveaway:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Not Found", "No active giveaway matches that message ID."),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        await self._resolve_giveaway(
            mid, giveaway["channel_id"], 0, giveaway["prize"],
            giveaway["winners_count"], giveaway["host_id"],
        )
        await interaction.followup.send(
            embed=ui_kit.success_embed("Giveaway Ended", "Winners drawn above!"),
            ephemeral=True,
        )

    @app_commands.command(name="giveaway_end", description="End an active giveaway immediately and draw winners.")
    @app_commands.describe(message_id="The message ID of the giveaway to end")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_end(self, interaction: discord.Interaction, message_id: str) -> None:
        """Force-end a running giveaway."""
        try:
            mid = int(message_id.strip())
        except ValueError:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Invalid ID", "Message IDs are numeric — enable Developer Mode and right-click → Copy Message ID."),
                ephemeral=True,
            )
            return
        await self._draw_now(interaction, mid)

    @app_commands.command(name="giveaway_reroll", description="Reroll winner(s) for a past giveaway.")
    @app_commands.describe(message_id="The message ID of the giveaway", count="How many winners to reroll (default 1)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_reroll(self, interaction: discord.Interaction, message_id: str, count: Optional[int] = 1) -> None:
        """Reroll random winner(s) from entries."""
        try:
            mid = int(message_id.strip())
        except ValueError:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Invalid ID", "Message IDs are numeric."),
                ephemeral=True,
            )
            return

        entries = await db.get_giveaway_entries(mid)
        if not entries:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("No Entries", "No entries found for that giveaway."),
                ephemeral=True,
            )
            return

        picks = random.sample(entries, k=min(len(entries), max(1, count or 1)))
        mentions = ", ".join(f"<@{uid}>" for uid in picks)
        e = ui_kit.info_embed(
            "🎉 Rerolled!",
            f"**New winner(s):** {mentions}\nDrawn from `{len(entries)}` entries.",
        )
        await interaction.response.send_message(embed=e)

    # ── 2. Vouches & Reputation ──────────────────────────────────────────────
    @app_commands.command(name="vouch_add", description="Submit a reputation review for a member.")
    @app_commands.describe(
        member="The member you are vouching for",
        rating="Star rating from 1 to 5",
        comment="Review / feedback comment",
    )
    @app_commands.guild_only()
    async def vouch_add(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        rating: app_commands.Range[int, 1, 5],
        comment: str,
    ) -> None:
        """Add a vouch for a server member."""
        if not interaction.guild:
            return

        if member.id == interaction.user.id:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Nice Try", "You can't vouch for yourself!"),
                ephemeral=True,
            )
            return
        if member.bot:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Bots Don't Need Reputation"), ephemeral=True
            )
            return

        vouch_id = await db.add_vouch(interaction.guild.id, member.id, interaction.user.id, rating, comment)
        stars = "⭐" * rating

        e = ui_kit.info_embed(
            "🌟 New Vouch",
            (
                f"**Target:** {member.mention}\n**Rating:** {stars} ({rating}/5)\n"
                f"**Comment:** {comment}\n**By:** {interaction.user.mention}"
            ),
            guild=interaction.guild,
        )
        e.set_footer(text=f"Vouch #{vouch_id}")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="vouch_list", description="Inspect all reputation vouches for a member.")
    @app_commands.describe(member="The member whose reviews to inspect")
    @app_commands.guild_only()
    async def vouch_list(self, interaction: discord.Interaction, member: discord.Member) -> None:
        """List reputation reviews for a user, paginated when long."""
        if not interaction.guild:
            return

        vouches = await db.get_vouches(interaction.guild.id, member.id)
        if not vouches:
            await interaction.response.send_message(
                embed=ui_kit.info_embed(
                    "⭐ No Reviews Yet",
                    f"{member.mention} has no recorded vouches.\nUse **/vouch_add** to review them.",
                ),
                ephemeral=True,
            )
            return

        avg_rating = sum(v["rating"] for v in vouches) / len(vouches)
        base = ui_kit.info_embed(
            f"⭐ Reputation — {member.display_name}",
            f"**Average:** `{avg_rating:.1f}/5.0` • **Reviews:** `{len(vouches)}`",
            guild=interaction.guild,
        )
        base.set_thumbnail(url=member.display_avatar.url)

        fields = [
            (
                f"{'⭐' * v['rating']} • <@{v['author_id']}> ({v['created_at'][:10]})",
                f"\"{v['comment']}\"",
                False,
            )
            for v in vouches
        ]

        from bot.utils.views import Paginator, paginate_fields

        pages = paginate_fields(base, fields, per_page=6)
        view = Paginator(pages, user=interaction.user)
        await interaction.response.send_message(embed=pages[0], view=view)

    # ── 3. Invites ───────────────────────────────────────────────────────────
    @app_commands.command(name="invites", description="Check invite stats for a member.")
    @app_commands.describe(member="Member to inspect (defaults to yourself)")
    @app_commands.guild_only()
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
        except discord.Forbidden:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Missing Permission",
                    "I need **Manage Server** to inspect invite stats.",
                ),
                ephemeral=True,
            )
            return

        user_invites = [inv for inv in guild_invites if inv.inviter and inv.inviter.id == target.id]
        total_uses = sum(inv.uses or 0 for inv in user_invites)

        e = ui_kit.info_embed(f"📨 Invite Stats — {target.display_name}", "", guild=interaction.guild)
        e.set_thumbnail(url=target.display_avatar.url)
        e.add_field(name="Invites Created", value=f"`{len(user_invites)}`", inline=True)
        e.add_field(name="Members Joined", value=f"`{total_uses}`", inline=True)
        await interaction.response.send_message(embed=e)


async def setup(bot: commands.Bot) -> None:
    """Register Community cog."""
    await bot.add_cog(Community(bot))
