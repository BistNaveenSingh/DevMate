"""
Tests for Phase 4 / Level 3-4 features.

- progression pure functions (XP curve, streaks, durations)
- challenge seed bank integrity
- database round-trips for new systems
"""

import json
from datetime import date

import pytest

from bot.utils.progression import (
    BADGES,
    advance_streak,
    level_from_xp,
    milestone_badges_for_level,
    milestone_badges_for_streak,
    parse_duration,
    should_post_daily,
    xp_for_level,
    xp_into_level,
)
def test_level_curve_boundaries():
    assert level_from_xp(0) == 0
    assert level_from_xp(99) == 0
    assert level_from_xp(100) == 1
    assert level_from_xp(2500) == 5
    assert level_from_xp(10000) == 10
    assert level_from_xp(-5) == 0


def test_xp_for_level_inverse():
    for level in (0, 1, 2, 7, 10, 25, 50):
        assert level_from_xp(xp_for_level(level)) == level


def test_xp_into_level_progress():
    into, needed = xp_into_level(150)
    assert into == 50
    assert needed == 300


def test_streak_same_day_noop():
    streak, best, advanced = advance_streak("2026-08-20", "2026-08-20", 4, 9)
    assert (streak, best, advanced) == (4, 9, False)


def test_streak_consecutive_day_increments():
    today = date.today().isoformat()
    yesterday = date.fromordinal(date.today().toordinal() - 1).isoformat()
    streak, best, advanced = advance_streak(yesterday, today, 6, 6)
    assert (streak, best, advanced) == (7, 7, True)


def test_streak_gap_resets():
    streak, best, advanced = advance_streak("2026-01-01", "2026-08-20", 30, 40)
    assert (streak, best, advanced) == (1, 40, True)


def test_parse_duration_formats():
    assert parse_duration("45s") == 45
    assert parse_duration("10m") == 600
    assert parse_duration("2h30m") == 9000
    assert parse_duration("1d") == 86400
    assert parse_duration("1w") == 604800


def test_parse_duration_invalid():
    assert parse_duration("") is None
    assert parse_duration("hello") is None
    assert parse_duration("0m") is None
    assert parse_duration("999999d") is None


def test_milestone_badge_helpers():
    assert milestone_badges_for_level(5) == ["level_5"]
    assert milestone_badges_for_level(6) == []
    assert milestone_badges_for_streak(7) == ["streak_7"]
    assert "giveaway_winner" in BADGES


# ── Challenge seed bank ──────────────────────────────────────────────────────

def test_challenge_seed_bank_integrity():
    from pathlib import Path

    path = Path("data/challenges.json")
    assert path.exists(), "data/challenges.json must exist"
    problems = json.loads(path.read_text(encoding="utf-8"))
    assert len(problems) >= 10

    titles = [p["title"].lower() for p in problems]
    assert len(titles) == len(set(titles)), "titles must be unique"

    for p in problems:
        assert p["difficulty"] in ("Easy", "Medium", "Hard")
        assert 1 <= len(p.get("hints", [])) <= 3
        assert p.get("statement")


@pytest.mark.asyncio
async def test_ensure_challenges_seeded(tmp_path):
    from bot.services.database import Database

    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps([
        {"title": "Alpha", "difficulty": "Easy", "tags": ["x"], "statement": "s", "hints": ["h1"]},
        {"title": "Beta", "difficulty": "Hard", "tags": [], "statement": "s2"},
    ]), encoding="utf-8")

    db = Database(db_path=tmp_path / "t.db")
    await db.initialize()
    added = await db.ensure_challenges_seeded(seed)
    assert added == 2
    # Second call is a no-op
    assert await db.ensure_challenges_seeded(seed) == 0

    ch = await db.random_challenge("Hard")
    assert ch and ch["title"] == "Beta"


# ── Database round-trips ─────────────────────────────────────────────────────

@pytest.fixture
def temp_db(tmp_path):
    from bot.services.database import Database

    return Database(db_path=tmp_path / "features.db")


@pytest.mark.asyncio
async def test_poll_vote_replace_and_tally(temp_db):
    await temp_db.initialize()
    from datetime import datetime, timezone

    await temp_db.create_poll(1, 100, 200, 300, "Q?", '["A","B"]', None)
    poll = await temp_db.get_poll(1)
    assert poll["options"] == ["A", "B"]

    await temp_db.cast_vote(1, 1, 0)
    await temp_db.cast_vote(1, 2, 1)
    await temp_db.cast_vote(1, 1, 1)  # switch vote
    tallies = await temp_db.tally_votes(1)
    assert tallies == {1: 2}
    await temp_db.close_poll(1)
    assert (await temp_db.get_poll(1))["is_closed"] == 1


@pytest.mark.asyncio
async def test_badge_insert_ignore_and_revoke(temp_db):
    await temp_db.initialize()
    assert await temp_db.award_badge(5, 6, "level_5") is True
    assert await temp_db.award_badge(5, 6, "level_5") is False
    badges = await temp_db.get_badges(5, 6)
    assert [b["badge_key"] for b in badges] == ["level_5"]
    assert await temp_db.revoke_badge(5, 6, "level_5") == 1


@pytest.mark.asyncio
async def test_reminders_due_filtering(temp_db):
    await temp_db.initialize()
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    rid_past = await temp_db.add_reminder(9, 1, 2, "past", now - timedelta(hours=1))
    rid_future = await temp_db.add_reminder(9, 1, 2, "future", now + timedelta(days=1))

    due = await temp_db.due_reminders(now.isoformat())
    assert [r["id"] for r in due] == [rid_past]

    await temp_db.mark_reminder_delivered(rid_past)
    assert await temp_db.due_reminders(now.isoformat()) == []
    assert await temp_db.remove_reminder(rid_future, 9) >= 1


@pytest.mark.asyncio
async def test_tag_uniqueness(temp_db):
    await temp_db.initialize()
    await temp_db.add_tag(1, "faq", "content", 42)
    # Exact duplicate violates the UNIQUE(guild_id, name) constraint.
    # Case-insensitivity is enforced at the cog layer via normalize().
    from sqlite3 import IntegrityError

    with pytest.raises(IntegrityError):
        await temp_db.add_tag(1, "faq", "dupe", 42)

    tag = await temp_db.get_tag(1, "faq")
    assert tag and tag["uses"] == 1


@pytest.mark.asyncio
async def test_xp_row_defaults_and_leaderboard(temp_db):
    await temp_db.initialize()
    row = await temp_db.get_member_xp(1, 7)
    assert row["xp"] == 0 and row["level"] == 0

    await temp_db.update_member_xp(1, 7, xp=500, level=2, streak=3, best_streak=5, last_active_day=None)
    top = await temp_db.top_xp(1)
    assert top[0]["user_id"] == 7
    rank = await temp_db.xp_rank(1, 99)  # unknown member ranks last
    assert rank == 2


@pytest.mark.asyncio
async def test_suggestions_counts(temp_db):
    await temp_db.initialize()
    await temp_db.save_suggestion(55, 1, 2, "Add emojis")
    await temp_db.update_suggestion_counts(55, up=4, down=1)
    rows = await temp_db.get_open_suggestions()
    assert rows[0]["votes_up"] == 4 and rows[0]["status"] == "open"
    await temp_db.set_suggestion_status(55, "approved")
    assert await temp_db.get_open_suggestions() == []


# ── Daily LeetCode broadcaster ───────────────────────────────────────────────

def test_should_post_daily_before_time():
    from datetime import datetime, timezone

    now = datetime(2026, 8, 23, 5, 30, tzinfo=timezone.utc)
    due, today = should_post_daily(now, None, hour=8, minute=0, utc_offset_hours=0)
    assert due is False
    assert today == "2026-08-23"


def test_should_post_daily_after_time_catches_up():
    """Bot restarts mid-day → still delivers (catch-up)."""
    from datetime import datetime, timezone

    now = datetime(2026, 8, 23, 14, 0, tzinfo=timezone.utc)
    due, _ = should_post_daily(now, None, hour=8, minute=0, utc_offset_hours=0)
    assert due is True


def test_should_post_daily_no_duplicate_same_day():
    from datetime import datetime, timezone

    now = datetime(2026, 8, 23, 14, 0, tzinfo=timezone.utc)
    due, _ = should_post_daily(now, last_date="2026-08-23", hour=8, minute=0, utc_offset_hours=0)
    assert due is False


def test_should_post_daily_positive_offset():
    """UTC+5 server wants 09:00 local = 04:00 UTC. At 04:05 UTC it's due."""
    from datetime import datetime, timezone

    now = datetime(2026, 8, 23, 4, 5, tzinfo=timezone.utc)
    due, today = should_post_daily(now, None, hour=9, minute=0, utc_offset_hours=5)
    assert due is True
    assert today == "2026-08-23"  # local date still the same day


def test_normalize_daily_payload():
    from bot.services.leetcode import normalize_daily

    raw = {
        "data": {
            "activeDailyCodingChallengeQuestion": {
                "date": "2026-08-23",
                "link": "/problems/two-sum/",
                "question": {
                    "acRate": 55.3,
                    "difficulty": "Easy",
                    "frontendQuestionId": "1",
                    "title": "Two Sum",
                    "titleSlug": "two-sum",
                    "paidOnly": False,
                    "topicTags": [{"name": "Array"}, {"name": "Hash Table"}],
                },
            }
        }
    }
    q = normalize_daily(raw)
    assert q["title"] == "Two Sum"
    assert q["question_id"] == "1"
    assert q["difficulty"] == "Easy"
    assert q["topics"] == ["Array", "Hash Table"]
    assert q["url"] == "https://leetcode.com/problems/two-sum/"
    assert q["premium"] is False


def test_normalize_daily_garbage_returns_none():
    from bot.services.leetcode import normalize_daily

    assert normalize_daily({}) is None
    assert normalize_daily({"data": {"activeDailyCodingChallengeQuestion": {"question": {}}}}) is None


@pytest.mark.asyncio
async def test_claim_daily_once_per_day(temp_db):
    await temp_db.initialize()
    assert await temp_db.claim_daily(1, 2, "2026-08-23") is True
    assert await temp_db.claim_daily(1, 2, "2026-08-23") is False
    # Different member or different day both succeed
    assert await temp_db.claim_daily(1, 3, "2026-08-23") is True
    assert await temp_db.claim_daily(1, 2, "2026-08-24") is True
