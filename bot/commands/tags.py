"""
DevMate — Custom Tags (server FAQ commands).

- /tag create/view/edit/delete/list
- Guild-scoped, lowercase names, usage counters.
"""

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.views import ConfirmView, Paginator, paginate_fields

logger = logging.getLogger("devmate.tags")

MAX_TAG_NAME = 32
MAX_TAG_CONTENT = 1000


def normalize(name: str) -> str:
    return name.strip().lower()[:MAX_TAG_NAME]


class Tags(commands.Cog):
    """Custom server tags."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="tag", description="Post a saved tag/FAQ entry by name.")
    @app_commands.describe(name="Name of the tag to show")
    @app_commands.guild_only()
    async def tag(self, interaction: discord.Interaction, name: str) -> None:
        """Show a tag publicly."""
        if not interaction.guild:
            return
        row = await db.get_tag(interaction.guild.id, normalize(name))
        if not row:
            await interaction.response.send_message(
                embed=ui_kit.error_embed(
                    "Tag Not Found",
                    f"No tag named `{normalize(name)}` here.",
                    hint="Browse all with `/tag_list`.",
                ),
                ephemeral=True,
            )
            return

        e = discord.Embed(
            title=f"🏷️ {row['name']}",
            description=row["content"],
            color=ui_kit.COLOR_INFO,
        )
        e.set_footer(text=f"Used {row['uses'] + 1} time(s)")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="tag_create", description="Create a new tag (custom command).")
    @app_commands.describe(name="Short tag name", content="What should it say?")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def tag_create(self, interaction: discord.Interaction, name: str, content: str) -> None:
        if not interaction.guild:
            return
        tag_name = normalize(name)
        if len(tag_name) < 2:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Name Too Short", "Tag names need at least 2 characters."), ephemeral=True
            )
            return
        try:
            await db.add_tag(interaction.guild.id, tag_name, content[:MAX_TAG_CONTENT], interaction.user.id)
        except Exception:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Already Exists", f"A tag named `{tag_name}` already exists."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                "Tag Created",
                f"`{tag_name}` saved! Anyone can use it with `/tag {tag_name}`.",
            )
        )

    @app_commands.command(name="tag_edit", description="Update the contents of a tag you manage.")
    @app_commands.describe(name="Tag to edit", content="New content")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def tag_edit(self, interaction: discord.Interaction, name: str, content: str) -> None:
        if not interaction.guild:
            return
        count = await db.edit_tag(interaction.guild.id, normalize(name), content[:MAX_TAG_CONTENT])
        if count:
            await interaction.response.send_message(embed=ui_kit.success_embed("Tag Updated"), ephemeral=True)
        else:
            await interaction.response.send_message(embed=ui_kit.error_embed("Tag Not Found"), ephemeral=True)

    @app_commands.command(name="tag_delete", description="Delete a tag permanently.")
    @app_commands.describe(name="Tag to remove")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def tag_delete(self, interaction: discord.Interaction, name: str) -> None:
        """Delete a tag with confirmation."""
        if not interaction.guild:
            return
        tag_name = normalize(name)
        e = ui_kit.warning_embed(f"Delete tag `{tag_name}`?", "This cannot be undone.")
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)
        await view.wait()
        if view.confirmed and await db.delete_tag(interaction.guild.id, tag_name):
            await interaction.followup.send(embed=ui_kit.success_embed("Tag Deleted"), ephemeral=True)

    @app_commands.command(name="tag_list", description="Browse every tag in this server.")
    @app_commands.guild_only()
    async def tag_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        rows = await db.list_tags(interaction.guild.id)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🏷️ No Tags Yet", "Admins can create one with `/tag_create`."),
                ephemeral=True,
            )
            return

        base = ui_kit.info_embed(
            f"🏷️ Tag Library — {len(rows)} tag(s)",
            "*Use `/tag <name>` to post any of these.*",
            guild=interaction.guild,
        )
        fields = [(f"`{r['name']}`", f"{r['uses']} uses • <@{r['author_id']}>", False) for r in rows]
        pages = paginate_fields(base, fields[:90], per_page=10)
        view = Paginator(pages, user=interaction.user)
        await interaction.response.send_message(embed=pages[0], view=view)


async def setup(bot: commands.Bot) -> None:
    """Register Tags cog."""
    await bot.add_cog(Tags(bot))
