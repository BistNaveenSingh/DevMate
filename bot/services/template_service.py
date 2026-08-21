"""
Template Service — handles exporting, wiping, and applying Discord server templates from JSON.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
from typing import Any, Callable, Coroutine

import discord

logger = logging.getLogger("devmate.template_service")

# Small delay between Discord API calls to respect rate limits
RATE_LIMIT_DELAY = 0.35


def parse_color(color_val: Any) -> discord.Color:
    """Parse color from int, hex string, or list/tuple."""
    if isinstance(color_val, int):
        return discord.Color(color_val)
    if isinstance(color_val, str):
        cleaned = color_val.lstrip("#")
        try:
            return discord.Color(int(cleaned, 16))
        except ValueError:
            return discord.Color.default()
    if isinstance(color_val, (list, tuple)) and len(color_val) == 3:
        return discord.Color.from_rgb(*color_val)
    return discord.Color.default()


def parse_permissions(perm_dict: dict[str, bool] | int | None) -> discord.Permissions:
    """Construct discord.Permissions from a dict of flags or an integer bitfield."""
    if isinstance(perm_dict, int):
        return discord.Permissions(perm_dict)
    if isinstance(perm_dict, dict):
        perms = discord.Permissions()
        for flag, value in perm_dict.items():
            if hasattr(perms, flag):
                setattr(perms, flag, bool(value))
        return perms
    return discord.Permissions.none()


def parse_permission_overwrite(
    overwrite_dict: dict[str, bool] | None,
) -> discord.PermissionOverwrite:
    """Construct a discord.PermissionOverwrite from allow/deny flags."""
    if not overwrite_dict:
        return discord.PermissionOverwrite()
    
    valid_flags = {
        k: v
        for k, v in overwrite_dict.items()
        if hasattr(discord.PermissionOverwrite, k)
    }
    return discord.PermissionOverwrite(**valid_flags)


class TemplateService:
    """Service to export, wipe, and apply server templates."""

    @staticmethod
    def validate_template(data: dict[str, Any]) -> tuple[bool, str]:
        """Validate that the provided dict matches the required template schema."""
        if not isinstance(data, dict):
            return False, "Template must be a JSON object (dictionary)."
        
        # Check optional fields if present
        if "roles" in data and not isinstance(data["roles"], list):
            return False, "'roles' must be a list of role definitions."

        if "categories" in data and not isinstance(data["categories"], list):
            return False, "'categories' must be a list of category definitions."

        if "channels" in data and not isinstance(data["channels"], list):
            return False, "'channels' must be a list of channel definitions."

        return True, "Valid template."

    @staticmethod
    async def export_guild(guild: discord.Guild) -> dict[str, Any]:
        """Export the guild's roles, categories, and channels into a JSON template."""
        data: dict[str, Any] = {
            "name": guild.name,
            "description": guild.description or "",
            "roles": [],
            "categories": [],
            "channels": [],
        }

        # Export roles (excluding @everyone and managed bot integration roles)
        for role in reversed(guild.roles):
            if role.is_default() or role.managed:
                continue
            role_data: dict[str, Any] = {
                "name": role.name,
                "color": f"#{role.color.value:06X}" if role.color.value else None,
                "hoist": role.hoist,
                "mentionable": role.mentionable,
                "permissions": {
                    perm: value
                    for perm, value in iter(role.permissions)
                    if value
                },
            }
            data["roles"].append(role_data)

        # Helper to export channel permissions
        def export_overwrites(channel: discord.abc.GuildChannel) -> list[dict[str, Any]]:
            overwrites_list: list[dict[str, Any]] = []
            for target, overwrite in channel.overwrites.items():
                target_type = "role" if isinstance(target, discord.Role) else "member"
                target_name = target.name if isinstance(target, discord.Role) else target.display_name
                
                allow_perms, deny_perms = overwrite.pair()
                allows = {p: True for p, v in iter(allow_perms) if v}
                denies = {p: False for p, v in iter(deny_perms) if v}
                merged = {**allows, **denies}
                if merged:
                    overwrites_list.append({
                        "type": target_type,
                        "name": target_name,
                        "permissions": merged,
                    })
            return overwrites_list

        # Export categories and nested channels
        for category in guild.categories:
            cat_data: dict[str, Any] = {
                "name": category.name,
                "permissions": export_overwrites(category),
                "channels": [],
            }

            for channel in category.channels:
                ch_type = "text"
                if isinstance(channel, discord.VoiceChannel):
                    ch_type = "voice"
                elif isinstance(channel, discord.StageChannel):
                    ch_type = "stage"
                elif isinstance(channel, discord.ForumChannel):
                    ch_type = "forum"

                ch_data: dict[str, Any] = {
                    "name": channel.name,
                    "type": ch_type,
                    "topic": getattr(channel, "topic", None),
                    "slowmode_delay": getattr(channel, "slowmode_delay", 0),
                    "nsfw": getattr(channel, "nsfw", False),
                    "permissions": export_overwrites(channel),
                }
                cat_data["channels"].append(ch_data)

            data["categories"].append(cat_data)

        # Export standalone channels (channels not in any category)
        for channel in guild.channels:
            if channel.category is None and not isinstance(channel, discord.CategoryChannel):
                ch_type = "text"
                if isinstance(channel, discord.VoiceChannel):
                    ch_type = "voice"
                elif isinstance(channel, discord.StageChannel):
                    ch_type = "stage"
                elif isinstance(channel, discord.ForumChannel):
                    ch_type = "forum"

                data["channels"].append({
                    "name": channel.name,
                    "type": ch_type,
                    "topic": getattr(channel, "topic", None),
                    "slowmode_delay": getattr(channel, "slowmode_delay", 0),
                    "nsfw": getattr(channel, "nsfw", False),
                    "permissions": export_overwrites(channel),
                })

        return data

    @staticmethod
    async def wipe_guild(
        guild: discord.Guild,
        keep_channel_id: int | None = None,
        progress_callback: Callable[[str], Coroutine[Any, Any, None]] | None = None,
    ) -> None:
        """Delete all channels and custom roles from the guild."""
        if progress_callback:
            await progress_callback("🧹 Deleting existing channels...")

        # 1. Delete all channels (leave the channel where the command is running for last)
        channels = list(guild.channels)
        deferred_channel = None

        # Identify protected community server channels that Discord locks
        protected_ids = set()
        if getattr(guild, "rules_channel", None):
            protected_ids.add(guild.rules_channel.id)
        if getattr(guild, "public_updates_channel", None):
            protected_ids.add(guild.public_updates_channel.id)

        for ch in channels:
            if keep_channel_id and ch.id == keep_channel_id:
                deferred_channel = ch
                continue
            # Skip community server channels that Discord locks
            if ch.id in protected_ids:
                logger.info("Skipping protected community channel '%s'", ch.name)
                continue
            try:
                await ch.delete(reason="DevMate Template Wipe")
                await asyncio.sleep(RATE_LIMIT_DELAY)
            except discord.HTTPException as e:
                logger.warning("Failed to delete channel %s: %s", ch.name, e)

        # 2. Delete non-managed custom roles
        if progress_callback:
            await progress_callback("🧹 Deleting custom roles...")

        bot_member = guild.me
        bot_top_role = bot_member.top_role

        for role in guild.roles:
            if role.is_default() or role.managed:
                continue
            # Can only delete roles lower than the bot's highest role
            if role < bot_top_role:
                try:
                    await role.delete(reason="DevMate Template Wipe")
                    await asyncio.sleep(RATE_LIMIT_DELAY)
                except discord.HTTPException as e:
                    logger.warning("Failed to delete role %s: %s", role.name, e)

        # Finally delete deferred channel if any
        if deferred_channel and deferred_channel.id != keep_channel_id:
            try:
                await deferred_channel.delete(reason="DevMate Template Wipe")
            except discord.HTTPException:
                pass

    @staticmethod
    async def apply_template(
        guild: discord.Guild,
        template_data: dict[str, Any],
        wipe_first: bool = True,
        keep_channel_id: int | None = None,
        progress_callback: Callable[[str], Coroutine[Any, Any, None]] | None = None,
    ) -> dict[str, Any]:
        """Apply a JSON server template to the guild."""
        stats = {
            "roles_created": 0,
            "categories_created": 0,
            "channels_created": 0,
            "errors": [],
        }

        # 1. Optionally wipe first
        if wipe_first:
            await TemplateService.wipe_guild(
                guild=guild,
                keep_channel_id=keep_channel_id,
                progress_callback=progress_callback,
            )

        # 2. Re-create Roles
        role_map: dict[str, discord.Role] = {
            "@everyone": guild.default_role,
        }

        roles_to_create = template_data.get("roles", [])
        if roles_to_create:
            if progress_callback:
                await progress_callback(f"👑 Creating {len(roles_to_create)} roles...")

            for r_data in roles_to_create:
                name = r_data.get("name", "Unnamed Role")
                color = parse_color(r_data.get("color"))
                hoist = bool(r_data.get("hoist", False))
                mentionable = bool(r_data.get("mentionable", False))
                perms = parse_permissions(r_data.get("permissions"))

                try:
                    role = await guild.create_role(
                        name=name,
                        color=color,
                        hoist=hoist,
                        mentionable=mentionable,
                        permissions=perms,
                        reason="DevMate Template Apply",
                    )
                    role_map[name] = role
                    stats["roles_created"] += 1
                    await asyncio.sleep(RATE_LIMIT_DELAY)
                except discord.HTTPException as e:
                    stats["errors"].append(f"Role '{name}': {e.text}")
                    logger.error("Failed to create role %s: %s", name, e)

        # Helper to construct permission overwrites with resolved role/member objects
        def resolve_overwrites(
            raw_overwrites: list[dict[str, Any]],
        ) -> dict[discord.Role | discord.Member, discord.PermissionOverwrite]:
            resolved: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {}
            for item in raw_overwrites:
                target_name = item.get("name")
                target_type = item.get("type", "role")
                raw_perms = item.get("permissions", {})
                overwrite = parse_permission_overwrite(raw_perms)

                if target_type == "role" and target_name in role_map:
                    resolved[role_map[target_name]] = overwrite
                elif target_name == "@everyone":
                    resolved[guild.default_role] = overwrite
            return resolved

        # 3. Create Categories & Nested Channels
        categories = template_data.get("categories", [])
        if categories:
            if progress_callback:
                await progress_callback(f"📁 Creating {len(categories)} categories...")

            for cat_data in categories:
                cat_name = cat_data.get("name", "Category")
                cat_overwrites = resolve_overwrites(cat_data.get("permissions", []))

                try:
                    category = await guild.create_category(
                        name=cat_name,
                        overwrites=cat_overwrites,
                        reason="DevMate Template Apply",
                    )
                    stats["categories_created"] += 1
                    await asyncio.sleep(RATE_LIMIT_DELAY)
                except discord.HTTPException as e:
                    stats["errors"].append(f"Category '{cat_name}': {e.text}")
                    logger.error("Failed to create category %s: %s", cat_name, e)
                    category = None

                # Create channels in category
                for ch_data in cat_data.get("channels", []):
                    ch_name = ch_data.get("name", "channel")
                    ch_type = ch_data.get("type", "text").lower()
                    topic = ch_data.get("topic")
                    slowmode = ch_data.get("slowmode_delay", 0)
                    nsfw = bool(ch_data.get("nsfw", False))
                    ch_overwrites = resolve_overwrites(ch_data.get("permissions", []))

                    try:
                        if ch_type == "voice":
                            await guild.create_voice_channel(
                                name=ch_name,
                                category=category,
                                overwrites=ch_overwrites,
                                reason="DevMate Template Apply",
                            )
                        elif ch_type == "stage":
                            await guild.create_stage_channel(
                                name=ch_name,
                                category=category,
                                overwrites=ch_overwrites,
                                reason="DevMate Template Apply",
                            )
                        else:  # Default to text
                            await guild.create_text_channel(
                                name=ch_name,
                                category=category,
                                topic=topic,
                                slowmode_delay=slowmode,
                                nsfw=nsfw,
                                overwrites=ch_overwrites,
                                reason="DevMate Template Apply",
                            )
                        stats["channels_created"] += 1
                        await asyncio.sleep(RATE_LIMIT_DELAY)
                    except discord.HTTPException as e:
                        stats["errors"].append(f"Channel '{ch_name}': {e.text}")
                        logger.error("Failed to create channel %s: %s", ch_name, e)

        # 4. Create Standalone Channels (if any)
        standalone_channels = template_data.get("channels", [])
        if standalone_channels:
            for ch_data in standalone_channels:
                ch_name = ch_data.get("name", "channel")
                ch_type = ch_data.get("type", "text").lower()
                topic = ch_data.get("topic")
                slowmode = ch_data.get("slowmode_delay", 0)
                nsfw = bool(ch_data.get("nsfw", False))
                ch_overwrites = resolve_overwrites(ch_data.get("permissions", []))

                try:
                    if ch_type == "voice":
                        await guild.create_voice_channel(
                            name=ch_name,
                            overwrites=ch_overwrites,
                            reason="DevMate Template Apply",
                        )
                    else:
                        await guild.create_text_channel(
                            name=ch_name,
                            topic=topic,
                            slowmode_delay=slowmode,
                            nsfw=nsfw,
                            overwrites=ch_overwrites,
                            reason="DevMate Template Apply",
                        )
                    stats["channels_created"] += 1
                    await asyncio.sleep(RATE_LIMIT_DELAY)
                except discord.HTTPException as e:
                    stats["errors"].append(f"Standalone Channel '{ch_name}': {e.text}")
                    logger.error("Failed to create standalone channel %s: %s", ch_name, e)

        return stats
