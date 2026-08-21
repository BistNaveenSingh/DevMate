"""
DevMate — Asynchronous SQLite Database Service.

Provides thread-safe persistence for moderation, warnings, support tickets,
automation (autoresponders, sticky messages, temp VCs), giveaways, invites,
vouches, message snipes, commerce storefront, and analytics.
"""

import asyncio
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("devmate.database")

DB_DIR = Path(os.getenv("DEVMATE_DATA_DIR", "data"))
DB_PATH = DB_DIR / "devmate.db"


class Database:
    """Async wrapper around SQLite for robust multi-guild storage."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = asyncio.Lock()

    def _get_connection(self) -> sqlite3.Connection:
        """Get a raw sqlite3 connection configured with foreign keys and dict-like rows."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema_sync(self) -> None:
        """Create all required tables and indices synchronously."""
        with self._get_connection() as conn:
            conn.executescript(
                """
                -- Guild Settings
                CREATE TABLE IF NOT EXISTS guild_settings (
                    guild_id INTEGER PRIMARY KEY,
                    log_channel_id INTEGER,
                    welcome_channel_id INTEGER,
                    goodbye_channel_id INTEGER,
                    verify_role_id INTEGER,
                    verify_channel_id INTEGER,
                    ticket_category_id INTEGER,
                    temp_vc_category_id INTEGER,
                    default_role_name TEXT,
                    welcome_banner_url TEXT
                );

                -- Moderation Warnings
                CREATE TABLE IF NOT EXISTS warnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                -- Channel Lockdown Cache
                CREATE TABLE IF NOT EXISTS lockdowns (
                    channel_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    original_perms TEXT NOT NULL
                );

                -- Support Tickets
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    claimed_by INTEGER,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL,
                    closed_at TEXT
                );

                -- Autoresponders
                CREATE TABLE IF NOT EXISTS autoresponders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    trigger_text TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    match_mode TEXT NOT NULL DEFAULT 'exact'
                );

                -- Sticky Messages
                CREATE TABLE IF NOT EXISTS sticky_messages (
                    channel_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    last_message_id INTEGER
                );

                -- Temporary Voice Channels (Join-to-Create)
                CREATE TABLE IF NOT EXISTS temp_vcs (
                    channel_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    owner_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                -- Giveaways
                CREATE TABLE IF NOT EXISTS giveaways (
                    message_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    host_id INTEGER NOT NULL,
                    prize TEXT NOT NULL,
                    winners_count INTEGER NOT NULL DEFAULT 1,
                    end_time TEXT NOT NULL,
                    is_ended INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS giveaway_entries (
                    message_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (message_id, user_id),
                    FOREIGN KEY (message_id) REFERENCES giveaways(message_id) ON DELETE CASCADE
                );

                -- Invite Tracking
                CREATE TABLE IF NOT EXISTS invites_snapshot (
                    guild_id INTEGER NOT NULL,
                    code TEXT NOT NULL,
                    inviter_id INTEGER,
                    uses INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, code)
                );

                CREATE TABLE IF NOT EXISTS member_joins (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    inviter_id INTEGER,
                    code TEXT,
                    joined_at TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                );

                -- Vouches & Reputation
                CREATE TABLE IF NOT EXISTS vouches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    target_user_id INTEGER NOT NULL,
                    author_id INTEGER NOT NULL,
                    rating INTEGER NOT NULL DEFAULT 5,
                    comment TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                -- Message Snipe Cache (Deletes & Edits)
                CREATE TABLE IF NOT EXISTS sniped_messages (
                    channel_id INTEGER PRIMARY KEY,
                    author_id INTEGER NOT NULL,
                    author_name TEXT NOT NULL,
                    author_avatar TEXT,
                    content TEXT NOT NULL,
                    attachments TEXT,
                    deleted_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sniped_edits (
                    channel_id INTEGER PRIMARY KEY,
                    author_id INTEGER NOT NULL,
                    author_name TEXT NOT NULL,
                    before_content TEXT NOT NULL,
                    after_content TEXT NOT NULL,
                    edited_at TEXT NOT NULL
                );

                -- Commerce: Products & Orders
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    price REAL NOT NULL DEFAULT 0.0,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    stock INTEGER NOT NULL DEFAULT -1, -- -1 represents unlimited
                    delivery_payload TEXT
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    customer_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL,
                    product_name TEXT NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    status TEXT NOT NULL DEFAULT 'completed',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
                );

                -- Analytics & Audit Metric Events
                CREATE TABLE IF NOT EXISTS analytics_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    details TEXT,
                    timestamp TEXT NOT NULL
                );

                -- Create Performance Indexes
                CREATE INDEX IF NOT EXISTS idx_warnings_guild_user ON warnings(guild_id, user_id);
                CREATE INDEX IF NOT EXISTS idx_tickets_guild_user ON tickets(guild_id, user_id);
                CREATE INDEX IF NOT EXISTS idx_autoresponders_guild ON autoresponders(guild_id);
                CREATE INDEX IF NOT EXISTS idx_vouches_target ON vouches(guild_id, target_user_id);
                CREATE INDEX IF NOT EXISTS idx_analytics_guild_time ON analytics_events(guild_id, timestamp);
                """
            )

    async def initialize(self) -> None:
        """Initialize the database schema asynchronously."""
        await asyncio.to_thread(self._init_schema_sync)
        logger.info("Database initialized at %s", self.db_path)

    # ── Generic Query Helpers ────────────────────────────────────────────────
    async def execute(self, query: str, parameters: Tuple[Any, ...] = ()) -> int:
        """Execute an INSERT/UPDATE/DELETE query and return the last row ID."""
        async with self._lock:
            def _sync_execute() -> int:
                with self._get_connection() as conn:
                    cursor = conn.execute(query, parameters)
                    conn.commit()
                    return cursor.lastrowid or cursor.rowcount

            return await asyncio.to_thread(_sync_execute)

    async def fetch_one(self, query: str, parameters: Tuple[Any, ...] = ()) -> Optional[Dict[str, Any]]:
        """Fetch a single row as a dictionary."""
        def _sync_fetch_one() -> Optional[Dict[str, Any]]:
            with self._get_connection() as conn:
                cursor = conn.execute(query, parameters)
                row = cursor.fetchone()
                return dict(row) if row else None

        return await asyncio.to_thread(_sync_fetch_one)

    async def fetch_all(self, query: str, parameters: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
        """Fetch all matching rows as a list of dictionaries."""
        def _sync_fetch_all() -> List[Dict[str, Any]]:
            with self._get_connection() as conn:
                cursor = conn.execute(query, parameters)
                rows = cursor.fetchall()
                return [dict(row) for row in rows]

        return await asyncio.to_thread(_sync_fetch_all)

    # ── Warnings System ──────────────────────────────────────────────────────
    async def add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        """Log a warning for a user."""
        now = datetime.now(timezone.utc).isoformat()
        return await self.execute(
            "INSERT INTO warnings (guild_id, user_id, moderator_id, reason, timestamp) VALUES (?, ?, ?, ?, ?)",
            (guild_id, user_id, moderator_id, reason, now),
        )

    async def get_warnings(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        """Get all warnings for a user in a guild."""
        return await self.fetch_all(
            "SELECT id, moderator_id, reason, timestamp FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY id DESC",
            (guild_id, user_id),
        )

    async def clear_warnings(self, guild_id: int, user_id: int, warning_id: Optional[int] = None) -> int:
        """Clear a specific warning or all warnings for a user."""
        if warning_id is not None:
            return await self.execute(
                "DELETE FROM warnings WHERE guild_id = ? AND user_id = ? AND id = ?",
                (guild_id, user_id, warning_id),
            )
        return await self.execute(
            "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )

    # ── Support Tickets ──────────────────────────────────────────────────────
    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int) -> int:
        """Create a new support ticket entry."""
        now = datetime.now(timezone.utc).isoformat()
        return await self.execute(
            "INSERT INTO tickets (guild_id, channel_id, user_id, status, created_at) VALUES (?, ?, ?, 'open', ?)",
            (guild_id, channel_id, user_id, now),
        )

    async def get_ticket_by_channel(self, channel_id: int) -> Optional[Dict[str, Any]]:
        """Get active or closed ticket record by channel ID."""
        return await self.fetch_one("SELECT * FROM tickets WHERE channel_id = ?", (channel_id,))

    async def claim_ticket(self, channel_id: int, moderator_id: int) -> None:
        """Mark a ticket as claimed by a staff member."""
        await self.execute("UPDATE tickets SET claimed_by = ? WHERE channel_id = ?", (moderator_id, channel_id))

    async def close_ticket(self, channel_id: int) -> None:
        """Mark a ticket as closed."""
        now = datetime.now(timezone.utc).isoformat()
        await self.execute("UPDATE tickets SET status = 'closed', closed_at = ? WHERE channel_id = ?", (now, channel_id))

    # ── Autoresponders ───────────────────────────────────────────────────────
    async def add_autoresponder(self, guild_id: int, trigger: str, response: str, match_mode: str = "exact") -> int:
        """Add an autoresponder trigger."""
        return await self.execute(
            "INSERT INTO autoresponders (guild_id, trigger_text, response_text, match_mode) VALUES (?, ?, ?, ?)",
            (guild_id, trigger.strip().lower(), response, match_mode),
        )

    async def get_autoresponders(self, guild_id: int) -> List[Dict[str, Any]]:
        """List all autoresponders for a guild."""
        return await self.fetch_all("SELECT * FROM autoresponders WHERE guild_id = ?", (guild_id,))

    async def delete_autoresponder(self, guild_id: int, ar_id: int) -> int:
        """Delete an autoresponder by ID."""
        return await self.execute("DELETE FROM autoresponders WHERE guild_id = ? AND id = ?", (guild_id, ar_id))

    # ── Sticky Messages ──────────────────────────────────────────────────────
    async def set_sticky_message(self, channel_id: int, guild_id: int, content: str) -> None:
        """Create or update sticky message for a channel."""
        await self.execute(
            "INSERT INTO sticky_messages (channel_id, guild_id, content, last_message_id) VALUES (?, ?, ?, NULL) "
            "ON CONFLICT(channel_id) DO UPDATE SET content = excluded.content",
            (channel_id, guild_id, content),
        )

    async def get_sticky_message(self, channel_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve sticky message configuration for a channel."""
        return await self.fetch_one("SELECT * FROM sticky_messages WHERE channel_id = ?", (channel_id,))

    async def update_sticky_last_id(self, channel_id: int, last_message_id: Optional[int]) -> None:
        """Update last sent sticky message ID."""
        await self.execute("UPDATE sticky_messages SET last_message_id = ? WHERE channel_id = ?", (last_message_id, channel_id))

    async def remove_sticky_message(self, channel_id: int) -> int:
        """Delete sticky message configuration for a channel."""
        return await self.execute("DELETE FROM sticky_messages WHERE channel_id = ?", (channel_id,))

    # ── Sniping ──────────────────────────────────────────────────────────────
    async def save_sniped_message(
        self,
        channel_id: int,
        author_id: int,
        author_name: str,
        author_avatar: Optional[str],
        content: str,
        attachments: List[str],
    ) -> None:
        """Cache deleted message for /snipe."""
        now = datetime.now(timezone.utc).isoformat()
        att_json = json.dumps(attachments)
        await self.execute(
            "INSERT INTO sniped_messages (channel_id, author_id, author_name, author_avatar, content, attachments, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(channel_id) DO UPDATE SET "
            "author_id=excluded.author_id, author_name=excluded.author_name, author_avatar=excluded.author_avatar, "
            "content=excluded.content, attachments=excluded.attachments, deleted_at=excluded.deleted_at",
            (channel_id, author_id, author_name, author_avatar, content, att_json, now),
        )

    async def get_sniped_message(self, channel_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve latest deleted message in a channel."""
        row = await self.fetch_one("SELECT * FROM sniped_messages WHERE channel_id = ?", (channel_id,))
        if row and row.get("attachments"):
            row["attachments"] = json.loads(row["attachments"])
        return row

    # ── Vouches ──────────────────────────────────────────────────────────────
    async def add_vouch(self, guild_id: int, target_user_id: int, author_id: int, rating: int, comment: str) -> int:
        """Add a reputation vouch for a user."""
        now = datetime.now(timezone.utc).isoformat()
        return await self.execute(
            "INSERT INTO vouches (guild_id, target_user_id, author_id, rating, comment, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (guild_id, target_user_id, author_id, rating, comment, now),
        )

    async def get_vouches(self, guild_id: int, target_user_id: int) -> List[Dict[str, Any]]:
        """Get all vouches for a user."""
        return await self.fetch_all(
            "SELECT * FROM vouches WHERE guild_id = ? AND target_user_id = ? ORDER BY id DESC",
            (guild_id, target_user_id),
        )

    # ── Giveaways ────────────────────────────────────────────────────────────
    async def create_giveaway(
        self,
        message_id: int,
        guild_id: int,
        channel_id: int,
        host_id: int,
        prize: str,
        winners_count: int,
        end_time: datetime,
    ) -> None:
        """Save a new giveaway."""
        await self.execute(
            "INSERT INTO giveaways (message_id, guild_id, channel_id, host_id, prize, winners_count, end_time, is_ended) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (message_id, guild_id, channel_id, host_id, prize, winners_count, end_time.isoformat()),
        )

    async def enter_giveaway(self, message_id: int, user_id: int) -> bool:
        """Enter a user into a giveaway. Returns True if entered, False if already entered."""
        try:
            await self.execute(
                "INSERT INTO giveaway_entries (message_id, user_id) VALUES (?, ?)",
                (message_id, user_id),
            )
            return True
        except Exception:
            return False

    async def get_giveaway_entries(self, message_id: int) -> List[int]:
        """Get all user IDs entered in a giveaway."""
        rows = await self.fetch_all("SELECT user_id FROM giveaway_entries WHERE message_id = ?", (message_id,))
        return [r["user_id"] for r in rows]

    async def end_giveaway(self, message_id: int) -> None:
        """Mark giveaway as ended."""
        await self.execute("UPDATE giveaways SET is_ended = 1 WHERE message_id = ?", (message_id,))

    # ── Commerce ─────────────────────────────────────────────────────────────
    async def add_product(
        self,
        guild_id: int,
        name: str,
        description: str,
        price: float,
        currency: str = "USD",
        stock: int = -1,
        delivery_payload: Optional[str] = None,
    ) -> int:
        """Add a product to the guild store."""
        return await self.execute(
            "INSERT INTO products (guild_id, name, description, price, currency, stock, delivery_payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (guild_id, name, description, price, currency, stock, delivery_payload),
        )

    async def get_products(self, guild_id: int) -> List[Dict[str, Any]]:
        """Get all products in a guild."""
        return await self.fetch_all("SELECT * FROM products WHERE guild_id = ? ORDER BY id ASC", (guild_id,))

    async def get_product(self, product_id: int) -> Optional[Dict[str, Any]]:
        """Get a single product by ID."""
        return await self.fetch_one("SELECT * FROM products WHERE id = ?", (product_id,))

    async def record_order(
        self,
        guild_id: int,
        customer_id: int,
        product_id: int,
        product_name: str,
        amount: float,
        currency: str = "USD",
    ) -> int:
        """Record a completed customer order."""
        now = datetime.now(timezone.utc).isoformat()
        return await self.execute(
            "INSERT INTO orders (guild_id, customer_id, product_id, product_name, amount, currency, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'completed', ?)",
            (guild_id, customer_id, product_id, product_name, amount, currency, now),
        )

    # ── Analytics ────────────────────────────────────────────────────────────
    async def track_event(self, guild_id: int, event_type: str, details: Optional[str] = None) -> None:
        """Track an analytics event."""
        now = datetime.now(timezone.utc).isoformat()
        await self.execute(
            "INSERT INTO analytics_events (guild_id, event_type, details, timestamp) VALUES (?, ?, ?, ?)",
            (guild_id, event_type, details, now),
        )

    async def get_analytics_summary(self, guild_id: int) -> Dict[str, int]:
        """Aggregate event counts for a guild."""
        rows = await self.fetch_all(
            "SELECT event_type, COUNT(*) as count FROM analytics_events WHERE guild_id = ? GROUP BY event_type",
            (guild_id,),
        )
        return {r["event_type"]: r["count"] for r in rows}


# Singleton database instance
db = Database()
