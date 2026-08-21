"""
DevMate — Automation Event Listeners.

Handles:
- Autoresponder pattern matching on message receipt.
- Sticky message re-pinning at channel bottoms.
- Join-to-Create temporary voice room lifecycle (creation and auto-cleanup).
"""

import asyncio
import logging
from typing import Dict

import discord
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.automation_handlers")

STICKY_LOCKS: Dict[int, asyncio.Lock] = {}


class AutomationHandlers(commands.Cog):
    """Event listeners for real-time automation."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Handle autoresponders and sticky messages."""
        if message.author.bot or not message.guild or not isinstance(message.channel, discord.TextChannel):
            return

        content = message.content.strip().lower()

        # ── 1. Autoresponders ───────────────────────────────────────────────
        if content:
            autoresponders = await db.get_autoresponders(message.guild.id)
            for ar in autoresponders:
                trig = ar["trigger_text"].lower()
                matched = (trig == content) if ar["match_mode"] == "exact" else (trig in content)
                if matched:
                    await message.channel.send(ar["response_text"])
                    break  # Fire only one matching autoresponder

        # ── 2. Sticky Messages ──────────────────────────────────────────────
        sticky_data = await db.get_sticky_message(message.channel.id)
        if sticky_data:
            ch_id = message.channel.id
            if ch_id not in STICKY_LOCKS:
                STICKY_LOCKS[ch_id] = asyncio.Lock()

            async with STICKY_LOCKS[ch_id]:
                last_id = sticky_data.get("last_message_id")
                if last_id:
                    try:
                        old_msg = await message.channel.fetch_message(last_id)
                        await old_msg.delete()
                    except Exception:
                        pass

                embed = discord.Embed(
                    description=f"📌 **STICKY NOTE:**\n\n{sticky_data['content']}",
                    color=discord.Color.from_rgb(52, 152, 219),
                )
                new_sticky = await message.channel.send(embed=embed)
                await db.update_sticky_last_id(ch_id, new_sticky.id)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Manage Join-to-Create temporary voice room lifecycle."""
        # 1. User joined a channel
        if after.channel and ("join to create" in after.channel.name.lower() or "➕" in after.channel.name):
            guild = member.guild
            cat = after.channel.category

            # Create private voice room for the member
            room_name = f"🔊 {member.display_name}'s Room"
            try:
                temp_vc = await guild.create_voice_channel(
                    name=room_name,
                    category=cat,
                    reason=f"Join-to-Create room for {member}",
                )
                await member.move_to(temp_vc)
                logger.info("Created temporary voice channel '%s' for %s", room_name, member)
            except Exception as e:
                logger.error("Failed to create temporary voice room: %s", e)

        # 2. User left a channel — check if old channel is an empty temporary room
        if before.channel and before.channel != after.channel:
            ch = before.channel
            # If channel is empty and is a generated room, delete it
            if len(ch.members) == 0 and ("'s room" in ch.name.lower() or "🔊" in ch.name):
                try:
                    await ch.delete(reason="Temporary voice channel empty")
                    logger.info("Deleted empty temporary voice channel '%s'", ch.name)
                except Exception as e:
                    logger.error("Failed to delete empty temporary voice room: %s", e)


async def setup(bot: commands.Bot) -> None:
    """Register AutomationHandlers cog."""
    await bot.add_cog(AutomationHandlers(bot))
