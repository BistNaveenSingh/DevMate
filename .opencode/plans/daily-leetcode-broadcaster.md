# Daily LeetCode Challenge Broadcaster — Execution Plan

> Decisions locked with user: support text + forum channels · per-server schedule w/ UTC offset ·
> "Mark Solved" button awards difficulty-based XP.

---

## Goal
Every day, DevMate automatically posts the official **LeetCode Daily Coding Challenge**
to a chosen Discord channel/forum, at a per-server configured time & timezone, with a
one-click "I Solved This" button that grants XP + streak credit (honor system).

Data source (verified working, no auth needed):
```
POST https://leetcode.com/graphql
{"query": "query questionOfToday { activeDailyCodingChallengeQuestion {
    date link
    question { acRate difficulty frontendQuestionId: questionFrontendId
               title titleSlug topicTags { name } paidOnly: isPaidOnly } } }"}
```

---

## 1. NEW `bot/services/leetcode.py`
- `DAILY_QUERY` constant (query above).
- `async fetch_daily(force: bool = False) -> Optional[dict]`
  - aiohttp session singleton (same pattern as github.py), 15s timeout.
  - Module-level cache keyed by response `date` → all guilds share ONE request/day.
  - Returns normalized dict:
    `{date, title, question_id, difficulty, topics: [str], ac_rate, url, premium}`
    (`url = "https://leetcode.com" + link`).
  - Network/parse failure → log + return None (caller retries next tick, does NOT mark posted).

## 2. Helpers — extend `bot/utils/progression.py`
```python
def should_post_daily(now_utc, last_date, hour, minute, utc_offset) -> tuple[bool, str]:
    """(should_post, today_local_iso). True once local clock passes target,
    until today's key is recorded — gives automatic catch-up after downtime."""
    local = now_utc + timedelta(hours=utc_offset)
    today = local.date().isoformat()
    if last_date == today: return False, today
    return (local.hour * 60 + local.minute) >= (hour * 60 + minute), today
```

## 3. DB (`bot/services/database.py`) — additive migrations
- `guild_settings` columns: `daily_channel_id INTEGER`, `daily_hour INTEGER`,
  `daily_minute INTEGER`, `daily_utc_offset INTEGER`, `daily_last_date TEXT`
- New table:
```sql
CREATE TABLE IF NOT EXISTS daily_claims (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    claim_date TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, claim_date)
);
```
- Methods: `claim_daily(g,u,date)->bool (INSERT OR IGNORE)`;
  settings whitelist/defaults updated (`get_guild_settings` falls back to 8 / 0 / 0).

## 4. NEW `bot/commands/daily_challenge.py`

### Commands — group `/daily`
| Command | Behaviour |
|---|---|
| `/daily set channel:#ch time:"08:30" utc_offset:5` | Validates TextChannel **or** ForumChannel; saves config; confirms card shows next post time |
| `/daily remove` | Clears the board |
| `/daily preview` | Posts today's problem immediately (no date mark, doesn't affect schedule) |
| `/daily status` | Config summary (channel, time, offset, last posted) |

### Scheduler
- `@tasks.loop(minutes=1)`: for each guild with `daily_channel_id`,
  call `should_post_daily(now, last_date, h, m, off)` → fetch cached daily → post →
  write `daily_last_date`. Catch-up after restarts is inherent (>= comparison).
- Posting `_deliver(channel, q) -> bool`:
  - TextChannel → `send(embed, view)`
  - ForumChannel → `create_thread(name="{id}. {title}", embed=...)` + send view inside
  - Forbidden/log errors → False, retried next minute tick.

### Embed + Button
- `daily_embed(guild, q)`: color by difficulty (reuse `DIFFICULTY_COLORS` from
  challenges.py); title `🟢/🟡/🔴 {id}. {title}`; description = topic chips +
  `🎯 {ac_rate:.1f}% acceptance` + `🔒 Premium` note when applicable;
  footer = LC date; Link button **Solve on LeetCode**.
- `LeetCodeSolveView` — SINGLE static custom_id `devmate_leet_solve` (persistent):
  callback → parse difficulty/date from the embed footer stored on the view instance
  (registered instances rebuilt per message are unnecessary — instead the view reads
  `interaction.message.embeds[0]` for date + difficulty, making ONE registration serve
  every daily post forever).
  Flow: `db.claim_daily()` → fresh? → `Engagement.grant_xp(guild, member, CHALLENGE_XP[difficulty])`
  (grant_xp already advances day-streak + level-up/badges) → success card with new totals;
  duplicate → ephemeral "already claimed today".
- `cog_load()`: `bot.add_view(LeetCodeSolveView())` once (static custom_id ⇒ survives restarts globally).

## 5. Integration edits
- `bot/main.py`: register `bot.commands.daily_challenge`.
- `bot/commands/help.py`: new category `"🧠 Dev Challenges"` in `OVERVIEW_ICONS`;
  map `challenge*`, `github`, `daily` commands into it.
- `tests/test_bot.py`: expected commands += `daily`.
- `README.md`: feature-map row for Daily LeetCode broadcaster.

## 6. Tests — extend `tests/test_features.py`
- `should_post_daily`: before-time → False; after-time → True; same-day rerun → False;
  offset crossing midnight (UTC 20:00 + offset 8 → next-day logic correct).
- `fetch_daily` normalizer: canned GraphQL JSON → normalized dict fields (pure fn
  `_normalize(payload)`) incl. premium flag + absolute URL.
- `claim_daily` round-trip: first True, second False, per-date isolation.
- Registry: `daily` command group loads.

## Execution order
3 (DB) → 2 (helpers) → 1 (service) → 4 (cog) → 5 (integration) → 6 (tests) → pytest green.
