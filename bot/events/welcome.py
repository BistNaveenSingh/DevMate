"""
DevMate — Welcome Greetings & Auto-Role Event Cog.

Greets new members when they join the server with a styled embed card
and assigns them a default role (e.g., 'GrindLens user' or 'Member').
"""

import logging
import os
from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db

logger = logging.getLogger("devmate.welcome")

# Accent color matching the crimson red theme from the design
EMBED_COLOR = discord.Color.from_rgb(235, 59, 74)  # #EB3B4A / #FF2A32


async def get_welcome_banner_url(guild_id: int) -> Optional[str]:
    """Banner URL from guild settings first, then env fallback."""
    settings = await db.get_guild_settings(guild_id)
    if settings.get("welcome_banner_url"):
        return settings["welcome_banner_url"]
    return os.getenv("WELCOME_BANNER_URL") or None


def get_default_role_names() -> List[str]:
    """Get the prioritized list of default role names from environment or defaults."""
    env_roles = os.getenv("DEFAULT_ROLE_NAME")
    if env_roles:
        return [r.strip() for r in env_roles.split(",") if r.strip()]
    # Default fallbacks: GrindLens user, Member
    return ["GrindLens user", "Member"]


def find_default_role(guild: discord.Guild) -> Optional[discord.Role]:
    """Find the configured or fallback default role in the guild."""
    role_id_str = os.getenv("DEFAULT_ROLE_ID")
    if role_id_str:
        try:
            role_id = int(role_id_str)
            role = guild.get_role(role_id)
            if role:
                return role
        except ValueError:
            logger.warning("Invalid DEFAULT_ROLE_ID configured: %s", role_id_str)

    role_names = get_default_role_names()
    for target_name in role_names:
        role = discord.utils.find(
            lambda r: r.name.lower() == target_name.lower(),
            guild.roles,
        )
        if role:
            return role

    return None


async def find_default_role_async(guild: discord.Guild) -> Optional[discord.Role]:
    """DB-configured default role first (from setup wizard), then env fallbacks."""
    settings = await db.get_guild_settings(guild.id)
    configured = settings.get("default_role_name")
    if configured:
        role = discord.utils.find(
            lambda r: r.name.lower() == str(configured).lower(),
            guild.roles,
        )
        if role:
            return role
    return find_default_role(guild)


async def create_welcome_embed(
    member: discord.Member,
    guild: discord.Guild,
    assigned_roles: Optional[List[discord.Role]] = None,
) -> discord.Embed:
    """Create the styled welcome embed matching the design layout."""
    # Header title
    title = f"WELCOME TO {guild.name.upper()}!"

    # Format join date (e.g. 21 August 2026)
    join_time = member.joined_at or discord.utils.utcnow()
    joined_date_str = join_time.strftime("%d %B %Y")

    # Member count
    member_count = guild.member_count or len(guild.members)

    # Format roles assigned
    if assigned_roles:
        roles_text = "\n".join(f"`{role.name}`" for role in assigned_roles)
    else:
        # Check if user has specific roles already (excluding @everyone)
        custom_roles = [r for r in member.roles if not r.is_default()]
        if custom_roles:
            roles_text = "\n".join(f"`{r.name}`" for r in custom_roles)
        else:
            default_candidate = find_default_role(guild)
            roles_text = f"`{default_candidate.name}`" if default_candidate else "`Member`"

    description = (
        f"Hey {member.mention} **Thanks For Joining!**\n\n"
        f"**Member Count:** {member_count}\n"
        f"**Joined:** {joined_date_str}\n"
        f"**Roles Assigned**\n"
        f"{roles_text}"
    )

    embed = discord.Embed(
        title=title,
        description=description,
        color=EMBED_COLOR,
        timestamp=join_time,
    )

    # User avatar as top-right thumbnail
    embed.set_thumbnail(url=member.display_avatar.url)

    # Optional banner image (setup wizard first, env fallback)
    banner_url = await get_welcome_banner_url(guild.id)
    if banner_url:
        embed.set_image(url=banner_url)

    # Footer
    embed.set_footer(
        text=f"Powered by {guild.name} • Member #{member_count}",
        icon_url=guild.icon.url if guild.icon else None,
    )

    return embed


def resolve_welcome_channel(guild: discord.Guild, settings: Optional[dict] = None) -> Optional[discord.TextChannel]:
    """Find the most appropriate channel to send the welcome message."""
    # 0. Channel chosen in the /setup wizard
    if settings and settings.get("welcome_channel_id"):
        channel = guild.get_channel(settings["welcome_channel_id"])
        if isinstance(channel, discord.TextChannel):
            return channel

    # 1. Configured channel ID
    channel_id_str = os.getenv("WELCOME_CHANNEL_ID")
    if channel_id_str:
        try:
            channel = guild.get_channel(int(channel_id_str))
            if isinstance(channel, discord.TextChannel):
                return channel
        except ValueError:
            logger.warning("Invalid WELCOME_CHANNEL_ID: %s", channel_id_str)

    # 2. Configured channel name
    channel_name = os.getenv("WELCOME_CHANNEL_NAME", "welcome")
    named_channel = discord.utils.find(
        lambda c: isinstance(c, discord.TextChannel) and c.name.lower() == channel_name.lower(),
        guild.channels,
    )
    if named_channel and isinstance(named_channel, discord.TextChannel):
        return named_channel

    # 3. System channel
    if guild.system_channel and guild.system_channel.permissions_for(guild.me).send_messages:
        return guild.system_channel

    # 4. Fallback search for common welcome / general channels
    for candidate_name in ["welcome", "joins", "greetings", "general", "chat"]:
        found = discord.utils.find(
            lambda c: isinstance(c, discord.TextChannel)
            and candidate_name in c.name.lower()
            and c.permissions_for(guild.me).send_messages,
            guild.channels,
        )
        if found and isinstance(found, discord.TextChannel):
            return found

    # 5. First text channel where the bot has send permissions
    for channel in guild.text_channels:
        if channel.permissions_for(guild.me).send_messages:
            return channel

    return None


class Welcome(commands.Cog):
    """Cog handling welcome messages and automatic role assignment for new members."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """Fires when a new member joins the guild."""
        guild = member.guild
        logger.info("New member joined: %s (ID: %s) in %s", member, member.id, guild.name)

        settings = await db.get_guild_settings(guild.id)
        assigned_roles: List[discord.Role] = []

        # ── 1. Assign Default Role ──────────────────────────────────────────
        default_role = await find_default_role_async(guild)
        if default_role:
            try:
                await member.add_roles(
                    default_role,
                    reason="DevMate: Default role assigned on member join",
                )
                assigned_roles.append(default_role)
                logger.info("Assigned role '%s' to %s", default_role.name, member)
            except discord.Forbidden:
                logger.warning(
                    "Missing permissions to assign role '%s' to %s. "
                    "Make sure the bot's highest role is positioned above '%s' and has 'Manage Roles'.",
                    default_role.name,
                    member,
                    default_role.name,
                )
            except discord.HTTPException as e:
                logger.error("Failed to assign role '%s' to %s: %s", default_role.name, member, e)
        else:
            logger.warning(
                "No default role found in guild '%s'. Configure DEFAULT_ROLE_NAME in .env or create 'GrindLens user' / 'Member' role.",
                guild.name,
            )

        # ── 2. Send Welcome Embed ───────────────────────────────────────────
        channel = resolve_welcome_channel(guild, settings)
        if not channel:
            logger.warning("Could not find a suitable text channel to send welcome message in '%s'", guild.name)
            return

        try:
            embed = await create_welcome_embed(member, guild, assigned_roles)
            await channel.send(content=f"Welcome {member.mention}!", embed=embed)
            logger.info("Sent welcome message for %s to channel #%s", member, channel.name)
        except discord.Forbidden:
            logger.warning("Bot lacks permission to send messages or embeds in #%s", channel.name)
        except Exception as e:
            logger.exception("Failed to send welcome message for %s: %s", member, e)

    @app_commands.command(
        name="testwelcome",
        description="Preview the welcome card embed for yourself or a mentioned member.",
    )
    @app_commands.describe(member="Optional member to simulate the welcome card for")
    async def testwelcome(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Slash command to preview the welcome card without needing a new join."""
        try:
            await interaction.response.defer()
        except discord.HTTPException as exc:
            if exc.code == 40060:
                logger.error(
                    "Test welcome interaction was already acknowledged. "
                    "Check that only one bot instance is using this token."
                )
                return
            raise

        target_member = member or (
            interaction.user if isinstance(interaction.user, discord.Member) else None
        )

        if not interaction.guild or not target_member:
            await interaction.followup.send(
                "❌ This command must be used within a server.",
                ephemeral=True,
            )
            return

        default_role = await find_default_role_async(interaction.guild)
        simulated_roles = [default_role] if default_role else []

        embed = await create_welcome_embed(target_member, interaction.guild, simulated_roles)
        await interaction.followup.send(
            content=f"Previewing welcome card for {target_member.mention}:",
            embed=embed,
        )


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(Welcome(bot))
