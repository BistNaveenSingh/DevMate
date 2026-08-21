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


@pytest.mark.asyncio
async def test_slash_commands_registered(bot):
    """After loading extensions, slash commands should exist in the tree."""
    await load_extensions(bot)

    command_names = [cmd.name for cmd in bot.tree.get_commands()]
    assert "ping" in command_names
    assert "hello" in command_names
    assert "help" in command_names
    assert "template" in command_names
    assert "testwelcome" in command_names
