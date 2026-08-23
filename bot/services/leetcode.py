"""
DevMate — LeetCode Daily Challenge Service.

Fetches the official Daily Coding Challenge via LeetCode's public GraphQL
endpoint (no auth). One request per day is shared across every guild through
a module-level cache.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import aiohttp

logger = logging.getLogger("devmate.leetcode")

LEETCODE_GRAPHQL = "https://leetcode.com/graphql"

DAILY_QUERY = """
query questionOfToday {
    activeDailyCodingChallengeQuestion {
        date
        link
        question {
            acRate
            difficulty
            frontendQuestionId: questionFrontendId
            title
            titleSlug
            paidOnly: isPaidOnly
            topicTags { name }
        }
    }
}
"""

_session: Optional[aiohttp.ClientSession] = None
_cache: Dict[str, Any] = {}  # date_key -> normalized payload


def normalize_daily(payload: dict) -> Optional[Dict[str, Any]]:
    """
    Pure transformer: raw GraphQL JSON -> clean dict. Unit-testable.

    Returns None when the response shape is unexpected or the problem is missing.
    """
    try:
        data = payload["data"]["activeDailyCodingChallengeQuestion"]
    except (KeyError, TypeError):
        return None

    q = data.get("question") or {}
    title = q.get("title")
    if not title:
        return None

    return {
        "date": data.get("date", ""),
        "title": title,
        "question_id": str(q.get("frontendQuestionId", "?")),
        "difficulty": q.get("difficulty", "Medium"),
        "topics": [t.get("name", "") for t in (q.get("topicTags") or []) if t.get("name")],
        "ac_rate": float(q.get("acRate") or 0.0),
        "url": f"https://leetcode.com{data.get('link', '')}",
        "premium": bool(q.get("paidOnly")),
    }


async def fetch_daily(force: bool = False) -> Optional[Dict[str, Any]]:
    """Get today's normalized daily challenge (cached per LC date)."""
    global _session

    today = datetime.now(timezone.utc).date().isoformat()
    if not force and _cache.get("_fetched_on") == today and "_payload" in _cache:
        return _cache["_payload"]

    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()

    try:
        async with _session.post(
            LEETCODE_GRAPHQL,
            json={"query": DAILY_QUERY, "operationName": "questionOfToday"},
            headers={"Content-Type": "application/json"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                logger.warning("LeetCode API returned HTTP %s — will retry next tick", resp.status)
                return None
            raw = await resp.json()
    except aiohttp.ClientError as err:
        logger.warning("LeetCode request failed: %s", err)
        return None

    normalized = normalize_daily(raw if isinstance(raw, dict) else {})
    if normalized is None:
        logger.warning("LeetCode response shape unexpected: %s", str(raw)[:200])
        return None

    _cache["_fetched_on"] = today
    _cache["_payload"] = normalized
    logger.info("Fetched LeetCode daily: %s. %s (%s)", normalized["question_id"], normalized["title"], normalized["difficulty"])
    return normalized


async def close_session() -> None:
    global _session
    if _session and not _session.closed:
        await _session.close()
    _session = None
