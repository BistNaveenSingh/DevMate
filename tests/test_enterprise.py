"""
Tests for DevMate Enterprise Modules (DB, Moderation, Tickets, Automation, Commerce, Snipes).
"""

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from bot.services.database import Database


@pytest.fixture
def temp_db(tmp_path: Path):
    """Create an isolated test SQLite database."""
    db_file = tmp_path / "test_devmate.db"
    test_database = Database(db_path=db_file)
    test_database._init_schema_sync()
    return test_database


@pytest.mark.asyncio
async def test_warnings_flow(temp_db: Database):
    """Test adding, retrieving, and clearing member warnings."""
    guild_id = 123456789
    user_id = 987654321
    mod_id = 111222333

    # Add 2 warnings
    w1 = await temp_db.add_warning(guild_id, user_id, mod_id, "Inappropriate language")
    w2 = await temp_db.add_warning(guild_id, user_id, mod_id, "Spamming links")

    warns = await temp_db.get_warnings(guild_id, user_id)
    assert len(warns) == 2
    assert warns[0]["id"] == w2  # Ordered by DESC
    assert warns[1]["id"] == w1

    # Clear 1 warning
    await temp_db.clear_warnings(guild_id, user_id, warning_id=w1)
    warns_after = await temp_db.get_warnings(guild_id, user_id)
    assert len(warns_after) == 1
    assert warns_after[0]["id"] == w2

    # Clear all remaining
    await temp_db.clear_warnings(guild_id, user_id)
    assert len(await temp_db.get_warnings(guild_id, user_id)) == 0


@pytest.mark.asyncio
async def test_tickets_flow(temp_db: Database):
    """Test support ticket lifecycle (create, claim, close)."""
    guild_id = 100
    channel_id = 200
    user_id = 300
    mod_id = 400

    tid = await temp_db.create_ticket(guild_id, channel_id, user_id)
    ticket = await temp_db.get_ticket_by_channel(channel_id)
    assert ticket is not None
    assert ticket["id"] == tid
    assert ticket["status"] == "open"
    assert ticket["claimed_by"] is None

    # Claim
    await temp_db.claim_ticket(channel_id, mod_id)
    ticket_claimed = await temp_db.get_ticket_by_channel(channel_id)
    assert ticket_claimed["claimed_by"] == mod_id

    # Close
    await temp_db.close_ticket(channel_id)
    ticket_closed = await temp_db.get_ticket_by_channel(channel_id)
    assert ticket_closed["status"] == "closed"
    assert ticket_closed["closed_at"] is not None


@pytest.mark.asyncio
async def test_autoresponders_and_stickies(temp_db: Database):
    """Test autoresponders and sticky messages."""
    guild_id = 555
    channel_id = 666

    # Autoresponder
    ar_id = await temp_db.add_autoresponder(guild_id, "rules", "Please read #rules!", match_mode="exact")
    ar_list = await temp_db.get_autoresponders(guild_id)
    assert len(ar_list) == 1
    assert ar_list[0]["trigger_text"] == "rules"

    # Sticky Message
    await temp_db.set_sticky_message(channel_id, guild_id, "Welcome to the channel!")
    sticky = await temp_db.get_sticky_message(channel_id)
    assert sticky is not None
    assert sticky["content"] == "Welcome to the channel!"

    await temp_db.update_sticky_last_id(channel_id, 999999)
    sticky_updated = await temp_db.get_sticky_message(channel_id)
    assert sticky_updated["last_message_id"] == 999999


@pytest.mark.asyncio
async def test_sniping_and_vouches(temp_db: Database):
    """Test message sniping and reputation vouches."""
    channel_id = 777
    user_id = 888

    # Snipe
    await temp_db.save_sniped_message(
        channel_id=channel_id,
        author_id=user_id,
        author_name="User#1234",
        author_avatar="https://cdn.discord.com/avatar.png",
        content="Secret message",
        attachments=["https://cdn.discord.com/file.png"],
    )
    sniped = await temp_db.get_sniped_message(channel_id)
    assert sniped is not None
    assert sniped["content"] == "Secret message"
    assert sniped["attachments"] == ["https://cdn.discord.com/file.png"]

    # Vouch
    v_id = await temp_db.add_vouch(100, target_user_id=200, author_id=300, rating=5, comment="Great seller!")
    vouches = await temp_db.get_vouches(100, target_user_id=200)
    assert len(vouches) == 1
    assert vouches[0]["rating"] == 5
    assert vouches[0]["comment"] == "Great seller!"


@pytest.mark.asyncio
async def test_commerce_store(temp_db: Database):
    """Test products catalog and order fulfillment."""
    guild_id = 999
    pid = await temp_db.add_product(
        guild_id=guild_id,
        name="VIP Subscription",
        description="30 days VIP access",
        price=14.99,
        delivery_payload="ROLE_KEY_12345",
    )
    products = await temp_db.get_products(guild_id)
    assert len(products) == 1
    assert products[0]["name"] == "VIP Subscription"
    assert products[0]["price"] == 14.99

    order_id = await temp_db.record_order(
        guild_id=guild_id,
        customer_id=123,
        product_id=pid,
        product_name="VIP Subscription",
        amount=14.99,
    )
    assert order_id > 0
