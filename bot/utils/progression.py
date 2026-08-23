"""
DevMate — Progression Math (pure functions, no Discord imports).

XP curve, day-streak logic, duration parsing, and the badge catalog.
Kept Discord-free so it is trivially unit-testable.
"""

import re
from datetime import date, timedelta
from typing import List, Optional, Tuple

# ── XP curve ─────────────────────────────────────────────────────────────────
# Reaching level L costs 100 * L² total XP. Level 5 = 2,500 XP (~125 messages),
# level 10 = 10,000 XP, level 25 = 62,500 XP.


def xp_for_level(level: int) -> int:
    """Total XP required to reach the given level."""
    return 100 * max(0, level) * max(0, level)


def level_from_xp(xp: int) -> int:
    """Current level derived from total XP."""
    return int((max(0, xp) // 100) ** 0.5)


def xp_into_level(xp: int) -> Tuple[int, int]:
    """(progress into current level, XP needed for next level)."""
    level = level_from_xp(xp)
    base = xp_for_level(level)
    next_base = xp_for_level(level + 1)
    return max(0, xp - base), max(1, next_base - base)


# ── Streaks ──────────────────────────────────────────────────────────────────

def advance_streak(
    last_active_day: Optional[str],
    today: str,
    streak: int,
    best: int,
) -> Tuple[int, int, bool]:
    """
    Advance a daily-activity streak.

    Returns (new_streak, new_best, advanced_today).
    Dates are ISO strings (YYYY-MM-DD).
    """
    if last_active_day == today:
        return streak, best, False
    try:
        yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    except ValueError:
        yesterday = None

    if last_active_day == yesterday:
        new_streak = streak + 1
    else:
        new_streak = 1
    new_best = max(best, new_streak)
    return new_streak, new_best, True


# ── Durations ────────────────────────────────────────────────────────────────

_DURATION_RE = re.compile(r"^(?:\s*\d+\s*[smhdw]\s*)+$", re.IGNORECASE)
_UNIT_RE = re.compile(r"(\d+)\s*([smhdw])", re.IGNORECASE)
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
MAX_DURATION_SECONDS = 365 * 86400


def parse_duration(text: str) -> Optional[int]:
    """
    Parse human duration strings like '90s', '5m', '2h30m', '1d12h', '1w'.

    Returns total seconds, or None on invalid input / zero / over one year.
    """
    if not text or not _DURATION_RE.match(text.strip()):
        return None

    total = 0
    for amount, unit in _UNIT_RE.findall(text.lower()):
        total += int(amount) * _UNIT_SECONDS[unit]

    if total <= 0 or total > MAX_DURATION_SECONDS:
        return None
    return total


# ── Daily schedule ───────────────────────────────────────────────────────────

def should_post_daily(
    now_utc: "datetime",
    last_date: Optional[str],
    hour: int,
    minute: int,
    utc_offset_hours: int,
) -> Tuple[bool, str]:
    """
    Decide whether the daily broadcast is due for a guild.

    Returns (should_post, today_local_iso). Posts once the LOCAL clock has
    passed the target time and today hasn't been marked yet — so restarts or
    downtime mid-day still deliver (catch-up), never duplicates.
    """
    from datetime import datetime as _dt, timedelta as _td

    local = now_utc + _td(hours=utc_offset_hours)
    today = local.date().isoformat()
    if last_date == today:
        return False, today
    target_minutes = max(0, min(23, int(hour))) * 60 + max(0, min(59, int(minute)))
    now_minutes = local.hour * 60 + local.minute
    return now_minutes >= target_minutes, today


# ── Badge catalog ────────────────────────────────────────────────────────────
BADGES: dict = {
    "level_5": ("🥉", "Rising Star — reached level 5"),
    "level_10": ("🥈", "Veteran — reached level 10"),
    "level_25": ("🥇", "Elite — reached level 25"),
    "level_50": ("💎", "Legend — reached level 50"),
    "streak_7": ("🔥", "Week Warrior — 7-day activity streak"),
    "streak_30": ("🌋", "Month Machine — 30-day activity streak"),
    "first_solve": ("🧠", "First Blood — solved a challenge"),
    "challenge_10": ("📚", "Problem Slayer — solved 10 challenges"),
    "giveaway_winner": ("🎉", "Lucky One — won a giveaway"),
}

LEVEL_MILESTONE_BADGES = {5: "level_5", 10: "level_10", 25: "level_25", 50: "level_50"}
STREAK_MILESTONE_BADGES = {7: "streak_7", 30: "streak_30"}

CHALLENGE_XP = {"Easy": 50, "Medium": 120, "Hard": 250}


def milestone_badges_for_level(level: int) -> List[str]:
    """All level badges unlocked at exactly this level."""
    key = LEVEL_MILESTONE_BADGES.get(level)
    return [key] if key else []


def milestone_badges_for_streak(streak: int) -> List[str]:
    """Streak badges whose threshold was just crossed."""
    return [key for threshold, key in STREAK_MILESTONE_BADGES.items() if streak == threshold]
