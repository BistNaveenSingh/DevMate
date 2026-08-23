# DevMate — Phase 4 + Roadmap Levels 3–4 (Execution Plan)

> **Status:** Approved scope — awaiting edit permissions to implement.
> **Decisions locked with user:** Stay on SQLite · Honor-system challenge grading · Text + voice XP.

---

## Goal
Ship every remaining engagement feature plus roadmap Level 3 (XP, levels, streaks, badges,
leaderboard) and Level 4 (coding challenges, DSA, GitHub integration) using the existing
architecture: `bot/utils/ui_kit.py` design system, async SQLite service, persistent views,
ConfirmView/Paginator patterns, global error handler.

**Zero new dependencies** (aiohttp already ships with discord.py).

---

## 1. Database additions — `bot/services/database.py`

### Schema block (append before "Create Performance Indexes")
```sql
-- XP, Levels, Streaks
CREATE TABLE IF NOT EXISTS member_xp (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0, best_streak INTEGER NOT NULL DEFAULT 0,
    last_active_day TEXT, last_msg_ts REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS level_roles (
    guild_id INTEGER NOT NULL, level INTEGER NOT NULL, role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, level)
);
CREATE TABLE IF NOT EXISTS user_badges (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, badge_key TEXT NOT NULL,
    awarded_at TEXT NOT NULL, PRIMARY KEY (guild_id, user_id, badge_key)
);
-- Polls
CREATE TABLE IF NOT EXISTS polls (
    message_id INTEGER PRIMARY KEY, guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL, author_id INTEGER NOT NULL,
    question TEXT NOT NULL, options_json TEXT NOT NULL,
    end_time TEXT, is_closed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS poll_votes (
    message_id INTEGER NOT NULL, user_id INTEGER NOT NULL, choice INTEGER NOT NULL,
    PRIMARY KEY (message_id, user_id),
    FOREIGN KEY (message_id) REFERENCES polls(message_id) ON DELETE CASCADE
);
-- Reminders
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
    guild_id INTEGER, channel_id INTEGER NOT NULL, text TEXT NOT NULL,
    remind_at TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0
);
-- Suggestions
CREATE TABLE IF NOT EXISTS suggestions (
    message_id INTEGER PRIMARY KEY, guild_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL, content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    votes_up INTEGER NOT NULL DEFAULT 0, votes_down INTEGER NOT NULL DEFAULT 0
);
-- Tags
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
    name TEXT NOT NULL, content TEXT NOT NULL, author_id INTEGER NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0, UNIQUE (guild_id, name)
);
-- AFK
CREATE TABLE IF NOT EXISTS afk_status (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT 'AFK', since TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
-- Challenges (global bank shared across guilds)
CREATE TABLE IF NOT EXISTS challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
    difficulty TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '',
    statement TEXT NOT NULL, examples TEXT NOT NULL DEFAULT '',
    constraints TEXT NOT NULL DEFAULT '', hints_json TEXT NOT NULL DEFAULT '[]',
    created_by INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS challenge_solves (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, challenge_id INTEGER NOT NULL,
    solution TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'solved', solved_at TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, challenge_id)
);
-- Stat channels
CREATE TABLE IF NOT EXISTS stat_channels (
    guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, kind TEXT NOT NULL,
    PRIMARY KEY (guild_id, kind)
);

CREATE INDEX IF NOT EXISTS idx_member_xp_guild ON member_xp(guild_id, xp DESC);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(delivered, remind_at);
CREATE INDEX IF NOT EXISTS idx_solves_guild_user ON challenge_solves(guild_id, user_id);
```

### Additive migration (same PRAGMA pattern as existing)
- `guild_settings`: add column `suggestions_channel_id INTEGER`
- `giveaways`: `required_role_id` migration already exists

### New service methods (grouped)
- **XP:** `award_xp(guild_id, user_id, amount)` → returns dict(old_level, new_level,
  leveled_up, streak, streak_increased, best_streak, new_badges[list]). Internally:
  fetch row → xp += amount → recompute level via `progression.level_from_xp` → advance
  day-streak via `progression.advance_streak(today=UTC date)` → auto-badge milestones → upsert.
  `top_xp(guild_id, limit, offset)`, `get_member_xp`, `xp_rank(guild_id, user_id)`
- **Badges:** `award_badge(guild,user,key)->bool` (INSERT OR IGNORE), `get_badges`, `revoke_badge`
- **Level roles:** set/delete/get_level_roles; helper `roles_for_level(guild_id, level)`
- **Polls:** create_poll, get_poll, get_open_polls, close_poll, cast_vote (INSERT OR REPLACE),
  tally_votes -> {choice: n}
- **Reminders:** add/due(now_iso)/mark_delivered/user_list/remove(id,user_id)
- **Suggestions:** save/update_counts/set_status/get
- **Tags:** add (catch unique), get+increment_uses, edit, delete, list
- **AFK:** set_afk/get_afk/clear_afk/get_afk_users_for(mention_ids)
- **Challenges:** ensure_challenges_seeded(json_path) (insert only when table empty),
  count_challenges, random_challenge(difficulty?), daily_challenge(date_ordinal % count),
  get_challenge, add_challenge(admin), record_solve(INSERT OR IGNORE→bool),
  solve_count(challenge_id), user_solve_count, top_solvers(limit), recent_submissions(limit)

## 2. Pure helpers — NEW `bot/utils/progression.py`
Discord-free, unit-testable:
```python
level_from_xp(xp) -> int                      # int(sqrt(xp // 100)); L needs 100*L² XP
xp_for_level(level) -> int                    # 100 * L * L
xp_into_level(xp) -> (into, needed_for_next)
parse_duration("2h30m") -> seconds            # regex (\d+)([smhdw]); None on invalid; cap 365d
advance_streak(last_active_day, today, streak, best) -> (streak, best, advanced_today)
BADGES = {"level_5": ("🥉","Rising Star"), "level_10": ("🥈","Veteran"),
          "level_25": ("🥇","Elite"), "level_50": ("💎","Legend"),
          "streak_7": ("🔥","Week Warrior"), "streak_30": ("🌋","Month Machine"),
          "first_solve": ("🧠","First Blood"), "challenge_10": ("📚","Problem Slayer"),
          "giveaway_winner": ("🎉","Lucky One")}
```

## 3. Seed bank — NEW `data/challenges.json`
15 classic DSA problems: two-sum, valid-parentheses, reverse-string, fizzbuzz, palindrome,
anagram, max-subarray (Kadane), binary-search, merge-intervals, climbing-stairs (DP),
best-time-stock, missing-number, majority-element, roman-to-int, linked-list-cycle-detect.
Fields: title, difficulty(Easy/Medium), tags, statement, examples, constraints, hints[3].

## 4. Event pipeline — NEW `bot/events/engagement.py`
Single cog, three listeners (coexists safely with automod/automation handlers):
- `on_message`: ignore bots/DMs → clear own AFK (strip `[AFK] ` nickname, welcome-back embed) →
  reply once/30s per mentioned AFK user (reason + duration) → XP if past 60s cooldown
  (15–25 rand): award_xp → on leveled_up announce mini-embed (auto-delete 20s) +
  grant any `level_roles` ≤ new level + milestone badge checks.
- `on_voice_state_update`: join records timestamp in memory dict; leave awards
  `5 XP × minutes` (cap 60 min/session); also advances day-streak.
- Startup restore: none needed (stateless besides in-memory voice map).

## 5. Feature cogs — all under `bot/commands/`

### polls.py — group `poll`
- `/poll create question options:"A|B|C" [duration_minutes]` (2–10 options via pipe split)
  → numbered buttons 1️⃣–🔟, custom_ids `devmate_poll:{mid}:{idx}` (timeout=None);
  vote → ephemeral confirm + live bar-chart refresh of embed fields.
- `/poll close message_id` (author or manage_guild) → final results card.
- Timed polls auto-close via scheduled task (recreated at startup from open polls;
  expired-at-restart closes immediately).
- `cog_load`: re-register a view per open poll.

### reminders.py
- `/remind duration text` (ephemeral confirm w/ <t:ts:R>), `/reminder_list`,
  `/reminder_remove id`.
- `tasks.loop(seconds=30)` scanner: due & undelivered → try DM embed else channel ping;
  mark delivered; before_loop waits ready; safe on empty DB.

### suggestions.py
- `/suggest text` → posts to configured channel (else error card pointing to wizard);
  embed w/ 🕒 Pending status + live 👍/👎 counts.
- `/suggest_channel set|remove` (manage_guild).
- `SuggestionView(message_id)`: VoteUp/VoteDown buttons (1 vote each, switchable) +
  Approve ✅ / Deny ❌ visible to staff (manage_guild or configured staff_role_id).
- Status line updates on approve/deny; cog_load restores open suggestion views.

### tags.py — group `tag`
- `/tag create name content`, `/tag view name` (+uses++), `/tag edit`, `/tag delete`
  (author or manage_guild, ConfirmView), `/tag list` (paginated).
- Names normalized lowercase; content ≤ 1000 chars.

### afk.py
- `/afk [reason]` → stores row, tries nickname `[AFK] name` (ignores Forbidden).
- Clearing/replies handled by engagement.py listener.

### levels.py
- `/rank [member]`: progress bar `▰▰▱ x/y XP`, total XP, rank #, 🔥 streak/best,
  badges emoji row.
- `/leaderboard [page]`: paginated 10/page, medals for top 3, self-highlight note.
- `/givexp amount member` (admin; positive ≤ 10_000).
- Group `levelrole`: add/remove/list (role must be below bot's top role check).
- Group `badge`: give (choices from BADGES keys)/revoke/list.
- Group `statchannel`: add members|boosts|roles → creates voice channel
  `👥 Members: N` style; hourly rename loop + on-demand update with ≥600s per-channel
  throttle dict; remove.
- `/serverinfo`: owner, creation date (<t:f>), members/boosts, channel breakdown, roles.

### challenges.py — group `challenge`
- `today` (deterministic ordinal pick), `random [difficulty]`, `show id`.
- `hint` → ephemeral, progressive index per (user,id) in-memory.
- `submit id solution` → INSERT OR IGNORE solve; first time awards XP
  (E50/M120/H250) + `first_solve`/`challenge_10` badges + success card.
- `stats` → personal: solved count, bank progress bar, by-difficulty breakdown.
- `leaderboard` → top solvers.
- Admin: `add difficulty title` opens modal (statement/examples/constraints/hints);
  `review` → last 15 submissions (manage_guild).
- `cog_load`: ensure_challenges_seeded("data/challenges.json").

### github.py — group `github`
- aiohttp session singleton; `_gh_get(path)` adds optional `GITHUB_TOKEN`;
  error cards for 404 / 403 rate-limit (with reset <t:R>).
- `user <name>` profile card + top-3 starred repos (2 calls).
- `repo <owner/name>` stars/forks/issues/license/topics + link button.
- `issues owner/repo [state]`, `pulls ...` — 5 most recent.

## 6. Integration edits (existing files)
- `bot/main.py`: append 8 command modules + `bot.events.engagement` to load list.
- `bot/commands/setup.py`: dashboard row-1 gains 💡 **Suggestions** button →
  ChannelSelect step saving `suggestions_channel_id`; config summary field updated.
- `bot/commands/community.py`: `_resolve_giveaway` awards `giveaway_winner` badge to winners.
- `tests/test_bot.py`: extend expected commands: poll, suggest, suggest_channel, tag,
  afk, rank, leaderboard, givexp, levelrole, badge, statchannel, serverinfo, remind,
  reminder_list, reminder_remove, challenge, github.

## 7. Tests — NEW `tests/test_features.py`
- `parse_duration`: "90"→None, "2h30m"→9000, "1d"→86400, "45s", "1w", garbage→None.
- Level curve: 0→0, 99→0, 100→1, 2500→5, 10000→10; xp_for_level inverse round-trip.
- `advance_streak`: same-day no-op, yesterday→+1, gap→reset 1, best tracking.
- Challenge seeder: temp JSON loads, titles unique, hint arrays ≤3.
- DB round-trips (tmp_path Database instance, pattern from test_enterprise.py):
  award_xp leveling + streak across simulated days, badge insert-ignore,
  poll vote replace + tally, reminders due filter, tag uniqueness, suggestion counts.

## 8. Docs
README: flip roadmap rows 3–4 to ✅, add feature table section, document optional
`GITHUB_TOKEN`.

## Execution order
1 → 2 → 3 (foundation, parallel-safe) → 4 → 5 (cogs) → 6 (integration) → 7 → 8 → pytest/compileall green.
