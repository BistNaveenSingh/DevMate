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

                -- XP, Levels, Streaks
                CREATE TABLE IF NOT EXISTS member_xp (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    xp INTEGER NOT NULL DEFAULT 0,
                    level INTEGER NOT NULL DEFAULT 0,
                    streak INTEGER NOT NULL DEFAULT 0,
                    best_streak INTEGER NOT NULL DEFAULT 0,
                    last_active_day TEXT,
                    last_msg_ts REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (guild_id, user_id)
                );

                CREATE TABLE IF NOT EXISTS level_roles (
                    guild_id INTEGER NOT NULL,
                    level INTEGER NOT NULL,
                    role_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, level)
                );

                CREATE TABLE IF NOT EXISTS user_badges (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    badge_key TEXT NOT NULL,
                    awarded_at TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id, badge_key)
                );

                -- Polls
                CREATE TABLE IF NOT EXISTS polls (
                    message_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    author_id INTEGER NOT NULL,
                    question TEXT NOT NULL,
                    options_json TEXT NOT NULL,
                    end_time TEXT,
                    is_closed INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS poll_votes (
                    message_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    choice INTEGER NOT NULL,
                    PRIMARY KEY (message_id, user_id),
                    FOREIGN KEY (message_id) REFERENCES polls(message_id) ON DELETE CASCADE
                );

                -- Reminders
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    guild_id INTEGER,
                    channel_id INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    remind_at TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0
                );

                -- Suggestions
                CREATE TABLE IF NOT EXISTS suggestions (
                    message_id INTEGER PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    author_id INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    votes_up INTEGER NOT NULL DEFAULT 0,
                    votes_down INTEGER NOT NULL DEFAULT 0
                );

                -- Tags (custom commands)
                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    author_id INTEGER NOT NULL,
                    uses INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (guild_id, name)
                );

                -- AFK status
                CREATE TABLE IF NOT EXISTS afk_status (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT 'AFK',
                    since TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                );

                -- Coding challenges (global shared bank)
                CREATE TABLE IF NOT EXISTS challenges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    difficulty TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    statement TEXT NOT NULL,
                    examples TEXT NOT NULL DEFAULT '',
                    constraints TEXT NOT NULL DEFAULT '',
                    hints_json TEXT NOT NULL DEFAULT '[]',
                    created_by INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS challenge_solves (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    challenge_id INTEGER NOT NULL,
                    solution TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'solved',
                    solved_at TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id, challenge_id)
                );

                -- Auto-updating stat channels
                CREATE TABLE IF NOT EXISTS stat_channels (
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    PRIMARY KEY (guild_id, kind)
                );

                -- Daily LeetCode solve claims (one per member per local day)
                CREATE TABLE IF NOT EXISTS daily_claims (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    claim_date TEXT NOT NULL,
                    PRIMARY KEY (guild_id, user_id, claim_date)
                );

                -- Create Performance Indexes
                CREATE INDEX IF NOT EXISTS idx_warnings_guild_user ON warnings(guild_id, user_id);
                CREATE INDEX IF NOT EXISTS idx_tickets_guild_user ON tickets(guild_id, user_id);
                CREATE INDEX IF NOT EXISTS idx_autoresponders_guild ON autoresponders(guild_id);
                CREATE INDEX IF NOT EXISTS idx_vouches_target ON vouches(guild_id, target_user_id);
                CREATE INDEX IF NOT EXISTS idx_analytics_guild_time ON analytics_events(guild_id, timestamp);
                CREATE INDEX IF NOT EXISTS idx_member_xp_guild ON member_xp(guild_id, xp DESC);
                CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(delivered, remind_at);
                CREATE INDEX IF NOT EXISTS idx_solves_guild_user ON challenge_solves(guild_id, user_id);
                """
            )

            # ── Safe additive migrations for pre-existing databases ─────────
            cols = {row[1] for row in conn.execute("PRAGMA table_info(guild_settings)").fetchall()}
            migrations = {
                "staff_role_id": "INTEGER",
                "automod_invites": "INTEGER NOT NULL DEFAULT 1",
                "automod_phishing": "INTEGER NOT NULL DEFAULT 1",
                "automod_spam": "INTEGER NOT NULL DEFAULT 1",
                "exempt_role_id": "INTEGER",
                "suggestions_channel_id": "INTEGER",
                "daily_channel_id": "INTEGER",
                "daily_hour": "INTEGER",
                "daily_minute": "INTEGER",
                "daily_utc_offset": "INTEGER",
                "daily_last_date": "TEXT",
            }
            for column, ddl in migrations.items():
                if column not in cols:
                    conn.execute(f"ALTER TABLE guild_settings ADD COLUMN {column} {ddl}")

            gcols = {row[1] for row in conn.execute("PRAGMA table_info(giveaways)").fetchall()}
            if "required_role_id" not in gcols:
                conn.execute("ALTER TABLE giveaways ADD COLUMN required_role_id INTEGER")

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

    # ── Guild Settings (setup wizard persistence) ───────────────────────────
    SETTINGS_COLUMNS = {
        "log_channel_id",
        "welcome_channel_id",
        "goodbye_channel_id",
        "verify_role_id",
        "verify_channel_id",
        "ticket_category_id",
        "temp_vc_category_id",
        "default_role_name",
        "welcome_banner_url",
        "staff_role_id",
        "automod_invites",
        "automod_phishing",
        "automod_spam",
        "exempt_role_id",
        "suggestions_channel_id",
        "daily_channel_id",
        "daily_hour",
        "daily_minute",
        "daily_utc_offset",
        "daily_last_date",
    }

    async def get_guild_settings(self, guild_id: int) -> Dict[str, Any]:
        """Fetch the full settings row for a guild, with sane defaults."""
        row = await self.fetch_one("SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,))
        if row:
            return dict(row)
        return {
            "guild_id": guild_id,
            "log_channel_id": None,
            "welcome_channel_id": None,
            "goodbye_channel_id": None,
            "verify_role_id": None,
            "verify_channel_id": None,
            "ticket_category_id": None,
            "temp_vc_category_id": None,
            "default_role_name": None,
            "welcome_banner_url": None,
            "staff_role_id": None,
            "exempt_role_id": None,
            "suggestions_channel_id": None,
            "daily_channel_id": None,
            "daily_hour": None,
            "daily_minute": None,
            "daily_utc_offset": None,
            "daily_last_date": None,
            "automod_invites": 1,
            "automod_phishing": 1,
            "automod_spam": 1,
        }

    async def set_guild_setting(self, guild_id: int, column: str, value: Any) -> None:
        """Upsert one whitelisted settings column for a guild."""
        if column not in self.SETTINGS_COLUMNS:
            raise ValueError(f"Unknown settings column: {column}")
        await self.execute(
            f"INSERT INTO guild_settings (guild_id, {column}) VALUES (?, ?) "
            f"ON CONFLICT(guild_id) DO UPDATE SET {column} = excluded.{column}",
            (guild_id, value),
        )

    # ── Commerce: stock helpers ──────────────────────────────────────────────
    async def decrement_stock(self, product_id: int) -> bool:
        """Decrement stock by one for finite-stock products. False if out of stock."""
        row = await self.fetch_one("SELECT stock FROM products WHERE id = ?", (product_id,))
        if not row:
            return False
        if row["stock"] == 0:
            return False
        if row["stock"] > 0:
            await self.execute(
                "UPDATE products SET stock = stock - 1 WHERE id = ?", (product_id,)
            )
        return True

    async def delete_product(self, guild_id: int, product_id: int) -> int:
        """Delete a storefront product belonging to a guild."""
        return await self.execute(
            "DELETE FROM products WHERE id = ? AND guild_id = ?", (product_id, guild_id)
        )

    # ── Giveaways: active lookup ─────────────────────────────────────────────
    async def get_active_giveaway(self, message_id: int) -> Optional[Dict[str, Any]]:
        """Fetch a giveaway that has not ended yet."""
        return await self.fetch_one(
            "SELECT * FROM giveaways WHERE message_id = ? AND is_ended = 0", (message_id,)
        )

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
        required_role_id: Optional[int] = None,
    ) -> None:
        """Save a new giveaway."""
        await self.execute(
            "INSERT INTO giveaways (message_id, guild_id, channel_id, host_id, prize, winners_count, end_time, is_ended, required_role_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (message_id, guild_id, channel_id, host_id, prize, winners_count, end_time.isoformat(), required_role_id),
        )

    async def get_all_active_giveaways(self) -> List[Dict[str, Any]]:
        """Every unfinished giveaway (for restart recovery)."""
        return await self.fetch_all("SELECT * FROM giveaways WHERE is_ended = 0")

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

    # ── XP, Levels & Streaks ─────────────────────────────────────────────────
    async def get_member_xp(self, guild_id: int, user_id: int) -> Dict[str, Any]:
        """Fetch (or initialize defaults for) a member's XP row."""
        row = await self.fetch_one(
            "SELECT * FROM member_xp WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        if row:
            return dict(row)
        return {
            "guild_id": guild_id,
            "user_id": user_id,
            "xp": 0,
            "level": 0,
            "streak": 0,
            "best_streak": 0,
            "last_active_day": None,
            "last_msg_ts": 0.0,
        }

    async def update_member_xp(
        self,
        guild_id: int,
        user_id: int,
        *,
        xp: int,
        level: int,
        streak: int,
        best_streak: int,
        last_active_day: Optional[str],
    ) -> None:
        """Upsert a member's XP row (timestamp refreshed by caller)."""
        import time as _time

        await self.execute(
            """
            INSERT INTO member_xp (guild_id, user_id, xp, level, streak, best_streak, last_active_day, last_msg_ts)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                xp = excluded.xp,
                level = excluded.level,
                streak = excluded.streak,
                best_streak = excluded.best_streak,
                last_active_day = excluded.last_active_day,
                last_msg_ts = excluded.last_msg_ts
            """,
            (guild_id, user_id, xp, level, streak, best_streak, last_active_day, _time.time()),
        )

    async def get_member_last_ts(self, guild_id: int, user_id: int) -> float:
        row = await self.fetch_one(
            "SELECT last_msg_ts FROM member_xp WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        )
        return float(row["last_msg_ts"]) if row else 0.0

    async def top_xp(self, guild_id: int, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT user_id, xp, level, streak, best_streak FROM member_xp "
            "WHERE guild_id = ? ORDER BY xp DESC LIMIT ? OFFSET ?",
            (guild_id, limit, offset),
        )

    async def xp_rank(self, guild_id: int, user_id: int) -> int:
        """1-based leaderboard position by XP."""
        row = await self.fetch_one(
            "SELECT COUNT(*) + 1 AS rank FROM member_xp "
            "WHERE guild_id = ? AND xp > IFNULL((SELECT xp FROM member_xp WHERE guild_id = ? AND user_id = ?), 0)",
            (guild_id, guild_id, user_id),
        )
        return int(row["rank"]) if row else 1

    # ── Badges ───────────────────────────────────────────────────────────────
    async def award_badge(self, guild_id: int, user_id: int, badge_key: str) -> bool:
        """Grant a badge. True if newly awarded, False if already held."""
        now = datetime.now(timezone.utc).isoformat()
        count = await self.execute(
            "INSERT OR IGNORE INTO user_badges (guild_id, user_id, badge_key, awarded_at) VALUES (?, ?, ?, ?)",
            (guild_id, user_id, badge_key, now),
        )
        return count > 0

    async def get_badges(self, guild_id: int, user_id: int) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT badge_key, awarded_at FROM user_badges WHERE guild_id = ? AND user_id = ? ORDER BY awarded_at",
            (guild_id, user_id),
        )

    async def revoke_badge(self, guild_id: int, user_id: int, badge_key: str) -> int:
        return await self.execute(
            "DELETE FROM user_badges WHERE guild_id = ? AND user_id = ? AND badge_key = ?",
            (guild_id, user_id, badge_key),
        )

    # ── Level Roles ──────────────────────────────────────────────────────────
    async def set_level_role(self, guild_id: int, level: int, role_id: int) -> None:
        await self.execute(
            "INSERT INTO level_roles (guild_id, level, role_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, level) DO UPDATE SET role_id = excluded.role_id",
            (guild_id, level, role_id),
        )

    async def delete_level_role(self, guild_id: int, level: int) -> int:
        return await self.execute("DELETE FROM level_roles WHERE guild_id = ? AND level = ?", (guild_id, level))

    async def get_level_roles(self, guild_id: int) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT level, role_id FROM level_roles WHERE guild_id = ? ORDER BY level ASC", (guild_id,)
        )

    # ── Polls ────────────────────────────────────────────────────────────────
    async def create_poll(
        self,
        message_id: int,
        guild_id: int,
        channel_id: int,
        author_id: int,
        question: str,
        options_json: str,
        end_time: Optional[datetime],
    ) -> None:
        await self.execute(
            "INSERT INTO polls (message_id, guild_id, channel_id, author_id, question, options_json, end_time, is_closed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (message_id, guild_id, channel_id, author_id, question, options_json, end_time.isoformat() if end_time else None),
        )

    async def get_poll(self, message_id: int) -> Optional[Dict[str, Any]]:
        row = await self.fetch_one("SELECT * FROM polls WHERE message_id = ?", (message_id,))
        if row:
            row["options"] = json.loads(row["options_json"])
        return row

    async def get_open_polls(self) -> List[Dict[str, Any]]:
        rows = await self.fetch_all("SELECT * FROM polls WHERE is_closed = 0")
        for r in rows:
            r["options"] = json.loads(r["options_json"])
        return rows

    async def close_poll(self, message_id: int) -> None:
        await self.execute("UPDATE polls SET is_closed = 1 WHERE message_id = ?", (message_id,))

    async def cast_vote(self, message_id: int, user_id: int, choice: int) -> None:
        await self.execute(
            "INSERT INTO poll_votes (message_id, user_id, choice) VALUES (?, ?, ?) "
            "ON CONFLICT(message_id, user_id) DO UPDATE SET choice = excluded.choice",
            (message_id, user_id, choice),
        )

    async def tally_votes(self, message_id: int) -> Dict[int, int]:
        rows = await self.fetch_all(
            "SELECT choice, COUNT(*) AS n FROM poll_votes WHERE message_id = ? GROUP BY choice", (message_id,)
        )
        return {int(r["choice"]): int(r["n"]) for r in rows}

    # ── Reminders ────────────────────────────────────────────────────────────
    async def add_reminder(self, user_id: int, guild_id: Optional[int], channel_id: int, text: str, remind_at: datetime) -> int:
        return await self.execute(
            "INSERT INTO reminders (user_id, guild_id, channel_id, text, remind_at, delivered) VALUES (?, ?, ?, ?, ?, 0)",
            (user_id, guild_id, channel_id, text, remind_at.isoformat()),
        )

    async def due_reminders(self, now_iso: str) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT * FROM reminders WHERE delivered = 0 AND remind_at <= ? LIMIT 25", (now_iso,)
        )

    async def mark_reminder_delivered(self, reminder_id: int) -> None:
        await self.execute("UPDATE reminders SET delivered = 1 WHERE id = ?", (reminder_id,))

    async def user_reminders(self, user_id: int) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT id, text, remind_at FROM reminders WHERE user_id = ? AND delivered = 0 ORDER BY remind_at LIMIT 10",
            (user_id,),
        )

    async def remove_reminder(self, reminder_id: int, user_id: int) -> int:
        return await self.execute(
            "DELETE FROM reminders WHERE id = ? AND user_id = ? AND delivered = 0", (reminder_id, user_id)
        )

    # ── Suggestions ──────────────────────────────────────────────────────────
    async def save_suggestion(self, message_id: int, guild_id: int, author_id: int, content: str) -> None:
        await self.execute(
            "INSERT INTO suggestions (message_id, guild_id, author_id, content, status, votes_up, votes_down) "
            "VALUES (?, ?, ?, ?, 'open', 0, 0)",
            (message_id, guild_id, author_id, content),
        )

    async def update_suggestion_counts(self, message_id: int, up: int, down: int) -> None:
        await self.execute(
            "UPDATE suggestions SET votes_up = ?, votes_down = ? WHERE message_id = ?", (up, down, message_id)
        )

    async def set_suggestion_status(self, message_id: int, status: str) -> None:
        await self.execute("UPDATE suggestions SET status = ? WHERE message_id = ?", (status, message_id))

    async def get_open_suggestions(self) -> List[Dict[str, Any]]:
        return await self.fetch_all("SELECT * FROM suggestions WHERE status = 'open'")

    # ── Tags ─────────────────────────────────────────────────────────────────
    async def add_tag(self, guild_id: int, name: str, content: str, author_id: int) -> int:
        return await self.execute(
            "INSERT INTO tags (guild_id, name, content, author_id) VALUES (?, ?, ?, ?)",
            (guild_id, name, content, author_id),
        )

    async def get_tag(self, guild_id: int, name: str) -> Optional[Dict[str, Any]]:
        """Fetch a tag and bump its usage counter (no-op when missing)."""
        await self.execute(
            "UPDATE tags SET uses = uses + 1 WHERE guild_id = ? AND name = ?", (guild_id, name)
        )
        return await self.fetch_one("SELECT * FROM tags WHERE guild_id = ? AND name = ?", (guild_id, name))

    async def edit_tag(self, guild_id: int, name: str, content: str) -> int:
        return await self.execute(
            "UPDATE tags SET content = ? WHERE guild_id = ? AND name = ?", (content, guild_id, name)
        )

    async def delete_tag(self, guild_id: int, name: str) -> int:
        return await self.execute("DELETE FROM tags WHERE guild_id = ? AND name = ?", (guild_id, name))

    async def list_tags(self, guild_id: int) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT name, uses, author_id FROM tags WHERE guild_id = ? ORDER BY uses DESC, name ASC", (guild_id,)
        )

    # ── AFK ──────────────────────────────────────────────────────────────────
    async def set_afk(self, guild_id: int, user_id: int, reason: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.execute(
            "INSERT INTO afk_status (guild_id, user_id, reason, since) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET reason = excluded.reason, since = excluded.since",
            (guild_id, user_id, reason, now),
        )

    async def clear_afk(self, guild_id: int, user_id: int) -> int:
        return await self.execute("DELETE FROM afk_status WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))

    async def get_afk_entries_for(self, guild_id: int, user_ids: List[int]) -> List[Dict[str, Any]]:
        """AFK rows for any of the given users in this guild."""
        if not user_ids:
            return []
        placeholders = ",".join("?" * len(user_ids))
        return await self.fetch_all(
            f"SELECT * FROM afk_status WHERE guild_id = ? AND user_id IN ({placeholders})",
            (guild_id, *user_ids),
        )

    # ── Challenges ───────────────────────────────────────────────────────────
    async def ensure_challenges_seeded(self, seed_path) -> int:
        """Load the JSON problem bank once (only when table is empty). Returns inserted count."""
        row = await self.fetch_one("SELECT COUNT(*) AS n FROM challenges")
        if row and int(row["n"]) > 0:
            return 0

        path = Path(seed_path)
        if not path.exists():
            logger.warning("Challenge seed file missing: %s", path)
            return 0

        problems = json.loads(path.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc).isoformat()
        added = 0
        seen_titles: set = set()
        for p in problems:
            title = str(p.get("title", "")).strip()
            if not title or title.lower() in seen_titles:
                continue
            seen_titles.add(title.lower())
            await self.execute(
                "INSERT INTO challenges (title, difficulty, tags, statement, examples, constraints, hints_json, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)",
                (
                    title,
                    str(p.get("difficulty", "Easy")),
                    ",".join(p.get("tags", [])),
                    str(p.get("statement", "")),
                    str(p.get("examples", "")),
                    str(p.get("constraints", "")),
                    json.dumps(list(p.get("hints", []))[:3]),
                    now,
                ),
            )
            added += 1
        logger.info("Seeded %d challenge(s)", added)
        return added

    async def count_challenges(self) -> int:
        row = await self.fetch_one("SELECT COUNT(*) AS n FROM challenges")
        return int(row["n"]) if row else 0

    async def all_challenge_summaries(self) -> List[Dict[str, Any]]:
        return await self.fetch_all("SELECT id, title, difficulty, tags FROM challenges ORDER BY id")

    async def get_challenge(self, challenge_id: int) -> Optional[Dict[str, Any]]:
        row = await self.fetch_one("SELECT * FROM challenges WHERE id = ?", (challenge_id,))
        if row:
            row["hints"] = json.loads(row["hints_json"])
        return row

    async def random_challenge(self, difficulty: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if difficulty:
            row = await self.fetch_one(
                "SELECT * FROM challenges WHERE difficulty = ? ORDER BY RANDOM() LIMIT 1", (difficulty,)
            )
        else:
            row = await self.fetch_one("SELECT * FROM challenges ORDER BY RANDOM() LIMIT 1")
        if row:
            row["hints"] = json.loads(row["hints_json"])
        return row

    async def challenge_by_ordinal(self, ordinal: int) -> Optional[Dict[str, Any]]:
        total = await self.count_challenges()
        if total == 0:
            return None
        idx = ordinal % total
        row = await self.fetch_one("SELECT * FROM challenges ORDER BY id LIMIT 1 OFFSET ?", (idx,))
        if row:
            row["hints"] = json.loads(row["hints_json"])
        return row

    async def record_solve(self, guild_id: int, user_id: int, challenge_id: int, solution: str) -> bool:
        """Honor-system solve. True on first solve for this user+challenge+guild."""
        now = datetime.now(timezone.utc).isoformat()
        count = await self.execute(
            "INSERT OR IGNORE INTO challenge_solves (guild_id, user_id, challenge_id, solution, status, solved_at) "
            "VALUES (?, ?, ?, ?, 'solved', ?)",
            (guild_id, user_id, challenge_id, solution[:1500], now),
        )
        return count > 0

    async def has_solved(self, guild_id: int, user_id: int, challenge_id: int) -> bool:
        row = await self.fetch_one(
            "SELECT 1 AS x FROM challenge_solves WHERE guild_id = ? AND user_id = ? AND challenge_id = ?",
            (guild_id, user_id, challenge_id),
        )
        return row is not None

    async def user_solve_count(self, guild_id: int, user_id: int) -> int:
        row = await self.fetch_one(
            "SELECT COUNT(*) AS n FROM challenge_solves WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        )
        return int(row["n"]) if row else 0

    async def difficulty_breakdown(self, guild_id: int, user_id: int) -> Dict[str, int]:
        rows = await self.fetch_all(
            "SELECT c.difficulty AS diff, COUNT(*) AS n FROM challenge_solves s "
            "JOIN challenges c ON c.id = s.challenge_id WHERE s.guild_id = ? AND s.user_id = ? GROUP BY c.difficulty",
            (guild_id, user_id),
        )
        return {r["diff"]: int(r["n"]) for r in rows}

    async def top_solvers(self, guild_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT user_id, COUNT(*) AS solves FROM challenge_solves WHERE guild_id = ? "
            "GROUP BY user_id ORDER BY solves DESC LIMIT ?",
            (guild_id, limit),
        )

    async def recent_submissions(self, limit: int = 15) -> List[Dict[str, Any]]:
        return await self.fetch_all(
            "SELECT s.*, c.title AS challenge_title, c.difficulty AS difficulty FROM challenge_solves s "
            "JOIN challenges c ON c.id = s.challenge_id ORDER BY s.solved_at DESC LIMIT ?",
            (limit,),
        )

    # ── Daily LeetCode ───────────────────────────────────────────────────────
    async def get_daily_config(self, guild_id: int) -> Dict[str, Any]:
        """Daily broadcaster config with sane defaults (08:00 UTC)."""
        s = await self.get_guild_settings(guild_id)
        return {
            "channel_id": s.get("daily_channel_id"),
            "hour": s.get("daily_hour") if s.get("daily_hour") is not None else 8,
            "minute": s.get("daily_minute") if s.get("daily_minute") is not None else 0,
            "utc_offset": s.get("daily_utc_offset") if s.get("daily_utc_offset") is not None else 0,
            "last_date": s.get("daily_last_date"),
        }

    async def claim_daily(self, guild_id: int, user_id: int, claim_date: str) -> bool:
        """Mark today's problem solved for a member. True on first claim."""
        count = await self.execute(
            "INSERT OR IGNORE INTO daily_claims (guild_id, user_id, claim_date) VALUES (?, ?, ?)",
            (guild_id, user_id, claim_date),
        )
        return count > 0

    # ── Stat Channels ────────────────────────────────────────────────────────
    async def set_stat_channel(self, guild_id: int, kind: str, channel_id: int) -> None:
        await self.execute(
            "INSERT INTO stat_channels (guild_id, kind, channel_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, kind) DO UPDATE SET channel_id = excluded.channel_id",
            (guild_id, kind, channel_id),
        )

    async def remove_stat_channel(self, guild_id: int, kind: str) -> int:
        return await self.execute("DELETE FROM stat_channels WHERE guild_id = ? AND kind = ?", (guild_id, kind))

    async def get_stat_channels(self, guild_id: int) -> List[Dict[str, Any]]:
        return await self.fetch_all("SELECT kind, channel_id FROM stat_channels WHERE guild_id = ?", (guild_id,))


# Singleton database instance
db = Database()
