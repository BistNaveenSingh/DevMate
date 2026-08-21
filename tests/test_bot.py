"""
Tests for Level 1 — bot creation and cog loading.

These tests verify the bot can be constructed and its extensions loaded
without needing a live Discord connection.
"""

import pytest
import pytest_asyncio

from bot.main import create_bot, load_extensions


@pytest.fixture
def bot():
    """Create a fresh bot instance for each test."""
    return create_bot()


@pytest.mark.asyncio
async def test_bot_has_correct_description(bot):
    """The bot description should match what we configured."""
    assert "DevMate" in bot.description


@pytest.mark.asyncio
async def test_load_extensions_succeeds(bot):
    """All Level 1 cogs should load without raising."""
    await load_extensions(bot)

    # After loading, the cogs should be registered
    cog_names = [name.lower() for name in bot.cogs]
    assert "ping" in cog_names
    assert "hello" in cog_names
    assert "help" in cog_names
    assert "templatecog" in cog_names
    assert "welcome" in cog_names
    assert "moderation" in cog_names
    assert "infoutility" in cog_names
    assert "tickets" in cog_names
    assert "automation" in cog_names
    assert "embedstudio" in cog_names
    assert "community" in cog_names
    assert "commerce" in cog_names
    assert "automod" in cog_names
    assert "automationhandlers" in cog_names
    assert "auditlogger" in cog_names
    assert "presencemanager" in cog_names


@pytest.mark.asyncio
async def test_slash_commands_registered(bot):
    """After loading extensions, slash commands should exist in the tree."""
    await load_extensions(bot)

    command_names = [cmd.name for cmd in bot.tree.get_commands()]
    expected = [
        "ping", "hello", "help", "template", "testwelcome",
        "ban", "unban", "kick", "timeout", "warn", "warnings", "clearwarnings",
        "lock", "unlock", "lockdown", "unlockdown", "nick", "role_all",
        "channel_clear", "channel_recreate", "memberinfo", "avatar", "banner",
        "scan_link", "scan_attachment", "botinfo", "status_set",
        "setup_verification", "ticket_panel", "autoresponder_add",
        "autoresponder_list", "autoresponder_delete", "sticky_set",
        "sticky_remove", "setup_voice_generator", "giveaway_start",
        "giveaway_reroll", "vouch_add", "vouch_list", "invites",
        "embed_builder", "embed_json", "snipe", "analytics",
        "product_add", "product_list", "product_view", "purchase", "orders",
    ]
    for cmd in expected:
        assert cmd in command_names, f"Expected slash command '{cmd}' to be registered"
