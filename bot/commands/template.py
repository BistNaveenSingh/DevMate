"""
/template — Slash commands to build, export, and wipe Discord server structures from JSON.
"""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.template_service import TemplateService

logger = logging.getLogger("devmate.commands.template")


class TemplateGroup(app_commands.Group):
    """Command group for server template operations."""

    def __init__(self) -> None:
        super().__init__(
            name="template",
            description="Build, export, and manage server layouts using JSON templates.",
            default_permissions=discord.Permissions(administrator=True),
        )


class TemplateCog(commands.Cog):
    """Cog handling all /template subcommands."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.template_group = TemplateGroup()
        self._register_subcommands()
        self.bot.tree.add_command(self.template_group)

    def cog_unload(self) -> None:
        self.bot.tree.remove_command(self.template_group.name, type=discord.AppCommandType.chat_input)

    def _register_subcommands(self) -> None:
        """Register all /template subcommands."""

        @self.template_group.command(
            name="apply",
            description="Build/rebuild the server from an attached JSON template.",
        )
        @app_commands.describe(
            template_file="The .json server template file to apply.",
            wipe_first="Wipe all existing channels and roles before building (Default: True).",
        )
        async def apply_cmd(
            interaction: discord.Interaction,
            template_file: discord.Attachment,
            wipe_first: bool = True,
        ) -> None:
            if not interaction.guild:
                await interaction.response.send_message(
                    "❌ This command can only be executed within a Discord server.",
                    ephemeral=True,
                )
                return

            # Check bot permissions
            bot_member = interaction.guild.me
            if not bot_member.guild_permissions.administrator and not (
                bot_member.guild_permissions.manage_channels
                and bot_member.guild_permissions.manage_roles
            ):
                await interaction.response.send_message(
                    "❌ I need **Administrator** or **Manage Channels + Manage Roles** permissions to build the server.",
                    ephemeral=True,
                )
                return

            # Validate file extension
            if not template_file.filename.lower().endswith(".json"):
                await interaction.response.send_message(
                    "❌ Invalid file type. Please upload a `.json` template file.",
                    ephemeral=True,
                )
                return

            try:
                await interaction.response.defer(thinking=True)
            except discord.HTTPException as exc:
                if exc.code == 40060:
                    logger.error(
                        "Template interaction was already acknowledged. "
                        "Check that only one bot instance is using this token."
                    )
                    return
                raise

            try:
                file_bytes = await template_file.read()
                data = json.loads(file_bytes.decode("utf-8"))
            except Exception as e:
                await interaction.followup.send(
                    f"❌ Failed to parse JSON file: `{e}`"
                )
                return

            is_valid, msg = TemplateService.validate_template(data)
            if not is_valid:
                await interaction.followup.send(f"❌ Template schema error: {msg}")
                return

            embed = discord.Embed(
                title="⚙️ Applying Server Template...",
                description="Starting the automated server build process. Please wait...",
                color=discord.Color.blue(),
            )
            status_msg = await interaction.followup.send(embed=embed)

            async def progress_update(text: str) -> None:
                try:
                    embed.description = text
                    await status_msg.edit(embed=embed)
                except Exception:
                    pass

            # Keep current channel from being deleted mid-process if we can
            current_ch_id = interaction.channel.id if interaction.channel else None

            try:
                stats = await TemplateService.apply_template(
                    guild=interaction.guild,
                    template_data=data,
                    wipe_first=wipe_first,
                    keep_channel_id=current_ch_id,
                    progress_callback=progress_update,
                )
            except Exception as exc:
                logger.exception("Template apply failed for guild %s", interaction.guild.id)
                failure_embed = discord.Embed(
                    title="❌ Server Template Failed",
                    description=f"The template could not be completed: `{exc}`",
                    color=discord.Color.red(),
                )
                try:
                    await status_msg.edit(embed=failure_embed)
                except discord.HTTPException:
                    await interaction.followup.send(embed=failure_embed)
                return

            result_embed = discord.Embed(
                title="✅ Server Template Applied Successfully!",
                description=f"Server **{data.get('name', interaction.guild.name)}** has been built.",
                color=discord.Color.green(),
            )
            result_embed.add_field(
                name="👑 Roles Created",
                value=str(stats["roles_created"]),
                inline=True,
            )
            result_embed.add_field(
                name="📁 Categories Created",
                value=str(stats["categories_created"]),
                inline=True,
            )
            result_embed.add_field(
                name="💬 Channels Created",
                value=str(stats["channels_created"]),
                inline=True,
            )

            if stats["errors"]:
                error_preview = "\n".join(stats["errors"][:5])
                if len(stats["errors"]) > 5:
                    error_preview += f"\n...and {len(stats['errors']) - 5} more."
                result_embed.add_field(
                    name="⚠️ Warnings / Skipped",
                    value=f"```{error_preview}```",
                    inline=False,
                )

            try:
                await status_msg.edit(embed=result_embed)
            except Exception:
                # If the status channel was deleted in a full wipe, send to first text channel found
                if interaction.guild.text_channels:
                    await interaction.guild.text_channels[0].send(embed=result_embed)

        @self.template_group.command(
            name="export",
            description="Export the current server structure into a downloadable JSON template.",
        )
        async def export_cmd(interaction: discord.Interaction) -> None:
            if not interaction.guild:
                await interaction.response.send_message(
                    "❌ This command can only be executed in a server.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(thinking=True)

            data = await TemplateService.export_guild(interaction.guild)
            json_text = json.dumps(data, indent=2)
            file_obj = discord.File(
                fp=io.BytesIO(json_text.encode("utf-8")),
                filename=f"{interaction.guild.name.lower().replace(' ', '_')}_template.json",
            )

            embed = discord.Embed(
                title="📦 Server Template Exported",
                description=(
                    f"Successfully exported **{len(data.get('roles', []))}** roles, "
                    f"**{len(data.get('categories', []))}** categories, and "
                    f"**{len(data.get('channels', []))}** standalone channels."
                ),
                color=discord.Color.gold(),
            )
            embed.set_footer(text="Use /template apply to restore or duplicate this template.")

            await interaction.followup.send(embed=embed, file=file_obj)

        @self.template_group.command(
            name="wipe",
            description="Wipe all channels and non-managed custom roles from the server.",
        )
        @app_commands.describe(
            confirm="Type 'CONFIRM' in all caps to proceed with the server wipe."
        )
        async def wipe_cmd(interaction: discord.Interaction, confirm: str) -> None:
            if not interaction.guild:
                await interaction.response.send_message(
                    "❌ This command can only be executed in a server.",
                    ephemeral=True,
                )
                return

            if confirm != "CONFIRM":
                await interaction.response.send_message(
                    "⚠️ Safety Check: To wipe the server, you must pass `confirm: CONFIRM` in all caps.",
                    ephemeral=True,
                )
                return

            # Check bot permissions
            bot_member = interaction.guild.me
            if not bot_member.guild_permissions.administrator and not (
                bot_member.guild_permissions.manage_channels
                and bot_member.guild_permissions.manage_roles
            ):
                await interaction.response.send_message(
                    "❌ I need **Manage Channels** and **Manage Roles** permissions to wipe the server.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(thinking=True)

            current_ch_id = interaction.channel.id if interaction.channel else None

            await TemplateService.wipe_guild(
                guild=interaction.guild,
                keep_channel_id=current_ch_id,
            )

            embed = discord.Embed(
                title="🧹 Server Wipe Complete",
                description="All channels and custom roles have been cleaned up.",
                color=discord.Color.red(),
            )
            await interaction.followup.send(embed=embed)

        @self.template_group.command(
            name="sample",
            description="Download an example JSON server template for community/developer servers.",
        )
        async def sample_cmd(interaction: discord.Interaction) -> None:
            sample_path = Path(__file__).parent.parent / "utils" / "sample_template.json"
            if not sample_path.exists():
                await interaction.response.send_message(
                    "❌ Sample template file not found.",
                    ephemeral=True,
                )
                return

            file_obj = discord.File(fp=str(sample_path), filename="sample_template.json")
            embed = discord.Embed(
                title="📄 Sample Discord Server Template",
                description=(
                    "Here is a ready-to-use template formatted for developers and gaming communities.\n\n"
                    "**How to use:**\n"
                    "1. Download `sample_template.json`\n"
                    "2. Modify categories, roles, or channels to your liking\n"
                    "3. Run `/template apply` and upload your edited JSON file!"
                ),
                color=discord.Color.blurple(),
            )
            await interaction.response.send_message(embed=embed, file=file_obj)


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(TemplateCog(bot))
