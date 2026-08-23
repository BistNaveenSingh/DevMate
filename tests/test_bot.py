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
        # Phase 2-3 additions
        "setup", "config", "reset_config", "giveaway_end",
        "product_edit", "product_delete",
        # Phase 4 / Level 3-4 additions
        "poll", "poll_close", "remind", "reminder_list", "reminder_remove",
        "suggest", "suggest_channel", "tag", "tag_create", "tag_edit",
        "tag_delete", "tag_list", "afk",
        "rank", "leaderboard", "givexp", "levelrole", "badge", "statchannel",
        "serverinfo", "challenge", "challenge_random", "challenge_show",
        "challenge_hint", "challenge_submit", "challenge_stats",
        "challenge_leaderboard", "challenge_add", "challenge_review",
        "github", "daily",
    ]
    for cmd in expected:
        assert cmd in command_names, f"Expected slash command '{cmd}' to be registered"


@pytest.mark.asyncio
async def test_ui_kit_and_views_importable():
    """Shared design system and reusable views should import cleanly."""
    from bot.utils import ui_kit
    from bot.utils.views import ConfirmView, Paginator, paginate_fields

    e = ui_kit.success_embed("Test", "body")
    assert e.title.startswith("✅")
    assert ui_kit.progress_bar(2, 10).startswith("▰▰▱")
    assert Paginator([e])  # single page disables arrows


@pytest.mark.asyncio
async def test_guild_settings_roundtrip(tmp_path):
    """Settings helpers should persist and whitelist columns."""
    from bot.services.database import Database

    db = Database(db_path=tmp_path / "s.db")
    await db.initialize()

    await db.set_guild_setting(1, "verify_role_id", 42)
    settings = await db.get_guild_settings(1)
    assert settings["verify_role_id"] == 42
    assert settings["automod_invites"] == 1  # default

    try:
        await db.set_guild_setting(1, "evil_column", 1)
        assert False, "column whitelist should raise"
    except ValueError:
        pass
