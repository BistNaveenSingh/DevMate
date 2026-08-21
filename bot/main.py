"""
DevMate — main entry point.

This module creates the Discord bot, loads command extensions (cogs),
and connects to the Discord Gateway.
"""

import asyncio
import logging
import os
import sys

import discord
from discord.ext import commands
from dotenv import load_dotenv

# ── Load environment variables ──────────────────────────────────────────────
load_dotenv()

DISCORD_TOKEN: str | None = os.getenv("DISCORD_TOKEN")

# ── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("devmate")


def create_bot() -> commands.Bot:
    """Create and configure the DevMate bot instance."""

    # Default intents + message content + server members intent for welcome greetings.
    intents = discord.Intents.default()
    intents.message_content = True  # needed if we ever read message text
    intents.members = True          # needed for on_member_join and member role assignment

    bot = commands.Bot(
        command_prefix="!",           # fallback prefix (we use slash commands)
        intents=intents,
        description="DevMate — AI-powered Discord coding assistant.",
    )

    # ── Lifecycle events ────────────────────────────────────────────────────
    @bot.event
    async def on_ready() -> None:
        """Fires once the bot has connected and the internal cache is ready."""
        assert bot.user is not None
        logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id)
        logger.info("Connected to %d guild(s)", len(bot.guilds))

        # Sync slash commands immediately to all connected guilds for instant availability
        for guild in bot.guilds:
            try:
                bot.tree.copy_global_to(guild=guild)
                synced_guild = await bot.tree.sync(guild=guild)
                logger.info("Synced %d slash command(s) to guild: %s", len(synced_guild), guild.name)
            except Exception as e:
                logger.warning("Failed to sync commands to guild %s: %s", guild.name, e)

        # Also sync globally
        synced = await bot.tree.sync()
        logger.info("Synced %d slash command(s) globally", len(synced))

    @bot.command(name="sync")
    @commands.has_permissions(administrator=True)
    async def sync_cmd(ctx: commands.Context) -> None:  # type: ignore[type-arg]
        """Prefix command `!sync` to force instant command sync in the current server."""
        if ctx.guild:
            bot.tree.copy_global_to(guild=ctx.guild)
            synced = await bot.tree.sync(guild=ctx.guild)
            await ctx.send(f"✅ Instantly synced **{len(synced)}** slash command(s) to this server!")
        else:
            synced = await bot.tree.sync()
            await ctx.send(f"✅ Synced **{len(synced)}** slash command(s) globally.")

    @bot.event
    async def on_command_error(
        ctx: commands.Context,  # type: ignore[type-arg]
        error: commands.CommandError,
    ) -> None:
        """Global error handler for prefix commands."""
        if isinstance(error, commands.CommandNotFound):
            return  # silently ignore unknown prefix commands
        logger.error("Unhandled command error: %s", error, exc_info=error)

    return bot


async def load_extensions(bot: commands.Bot) -> None:
    """Dynamically load every cog in bot/commands/, bot/events/, and bot/services/."""

    cog_modules = [
        "bot.commands.ping",
        "bot.commands.hello",
        "bot.commands.help",
        "bot.commands.template",
        "bot.commands.moderation",
        "bot.commands.info_utility",
        "bot.commands.tickets",
        "bot.commands.automation",
        "bot.commands.embed_studio",
        "bot.commands.community",
        "bot.commands.commerce",
        "bot.events.welcome",
        "bot.events.automod",
        "bot.events.automation_handlers",
        "bot.events.audit_logger",
        "bot.services.presence_manager",
    ]

    for module in cog_modules:
        try:
            await bot.load_extension(module)
            logger.info("Loaded extension: %s", module)
        except Exception:
            logger.exception("Failed to load extension: %s", module)


async def main() -> None:
    """Async entry point — initialize database, load extensions, and start the bot."""

    if not DISCORD_TOKEN:
        logger.critical(
            "DISCORD_TOKEN is not set. "
            "Copy .env.example → .env and add your token."
        )
        sys.exit(1)

    from bot.services.database import db

    await db.initialize()
    bot = create_bot()
    await load_extensions(bot)

    async with bot:
        await bot.start(DISCORD_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
