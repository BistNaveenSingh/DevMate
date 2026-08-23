"""
DevMate — Coding Challenges & DSA Practice (Level 4).

- Curated problem bank seeded from data/challenges.json
- /challenge today | random | show | hint | submit | stats | leaderboard
- Staff: /challenge add (modal), /challenge review
- Honor-system grading: submissions award XP instantly, staff can audit.
- No user code is ever executed.
"""

import logging
import os
from datetime import date, datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.progression import CHALLENGE_XP

logger = logging.getLogger("devmate.challenges")

SEED_PATH = os.path.join("data", "challenges.json")
DIFFICULTY_COLORS = {
    "Easy": ui_kit.COLOR_SUCCESS,
    "Medium": ui_kit.COLOR_WARNING,
    "Hard": ui_kit.COLOR_DANGER,
}


def challenge_embed(ch: dict, index: Optional[str] = None) -> discord.Embed:
    """Standard problem card."""
    color = DIFFICULTY_COLORS.get(ch["difficulty"], ui_kit.COLOR_PRIMARY)
    tags = ", ".join(t for t in ch["tags"].split(",") if t) or "general"
    header = f"{index} • " if index else ""
    e = discord.Embed(
        title=f"🧩 {header}{ch['title']}",
        description=ch["statement"],
        color=color,
    )
    e.add_field(name="Difficulty", value=f"`{ch['difficulty']}`", inline=True)
    e.add_field(name="Topics", value=f"`{tags}`", inline=True)
    e.add_field(name="Reward", value=f"`{CHALLENGE_XP.get(ch['difficulty'], 50)} XP`", inline=True)
    if ch.get("examples"):
        e.add_field(name="Examples", value=ch["examples"][:1024], inline=False)
    if ch.get("constraints"):
        e.add_field(name="Constraints", value=ch["constraints"][:1024], inline=False)
    e.set_footer(text=f"Problem #{ch['id']} • /challenge submit id:{ch['id']}")
    return e


class ChallengeSubmitModal(discord.ui.Modal):
    """Collect a solution write-up for a specific problem."""

    solution = discord.ui.TextInput(
        label="Your approach / solution",
        placeholder="Explain your idea and paste your code…",
        style=discord.TextStyle.paragraph,
        max_length=1500,
    )

    def __init__(self, cog: "Challenges", challenge_id: int, title: str, difficulty: str) -> None:
        super().__init__(title=f"Solve: {title[:40]}")
        self.cog = cog
        self.challenge_id = challenge_id
        self.difficulty = difficulty

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await self.cog.process_submission(interaction, self.challenge_id, str(self.solution.value))


class ChallengeAddModal(discord.ui.Modal):
    """Staff tool to add a new problem to the bank."""

    statement = discord.ui.TextInput(
        label="Problem statement",
        style=discord.TextStyle.paragraph,
        max_length=1200,
    )
    examples = discord.ui.TextInput(
        label="Examples",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )
    constraints = discord.ui.TextInput(
        label="Constraints",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=500,
    )
    hints = discord.ui.TextInput(
        label="Hints (one per line, max 3)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=600,
    )

    def __init__(self, title: str, difficulty: str, tags: str) -> None:
        super().__init__(title=f"Add: {title[:40]}")
        self.title_text = title
        self.difficulty = difficulty
        self.tags = tags

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from bot.services.database import db as _db

        now = datetime.now(timezone.utc).isoformat()
        hints = [h.strip() for h in str(self.hints.value).split("\n") if h.strip()][:3]
        import json as _json

        new_id = await _db.execute(
            "INSERT INTO challenges (title, difficulty, tags, statement, examples, constraints, hints_json, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                self.title_text.strip(),
                self.difficulty,
                self.tags,
                str(self.statement.value),
                str(self.examples.value or ""),
                str(self.constraints.value or ""),
                _json.dumps(hints),
                interaction.user.id,
                now,
            ),
        )
        await interaction.response.send_message(
            embed=ui_kit.success_embed(
                f"Problem #{new_id} Added",
                f"**{self.title_text}** (`{self.difficulty}`) joined the bank.",
            ),
            ephemeral=True,
        )


class Challenges(commands.Cog):
    """Coding challenge bank and solver progression."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._hint_index: dict = {}  # (user_id, challenge_id) -> next hint idx

    async def cog_load(self) -> None:
        try:
            added = await db.ensure_challenges_seeded(SEED_PATH)
            if added:
                logger.info("Challenge bank seeded with %d problem(s)", added)
        except Exception:
            logger.exception("Challenge seeding failed")

    async def process_submission(self, interaction: discord.Interaction, challenge_id: int, solution: str) -> None:
        """Honor-system solve handler shared by /challenge submit and the modal."""
        guild = interaction.guild
        ch = await db.get_challenge(challenge_id)
        if not ch or not guild:
            await interaction.followup.send(embed=ui_kit.error_embed("Problem Not Found"), ephemeral=True)
            return

        already = await db.has_solved(guild.id, interaction.user.id, challenge_id)
        if already:
            await interaction.followup.send(
                embed=ui_kit.warning_embed(
                    "Already Solved",
                    f"You've already cleared **{ch['title']}**. Try another one!",
                ),
                ephemeral=True,
            )
            return

        first_ever = await db.user_solve_count(guild.id, interaction.user.id) == 0
        fresh = await db.record_solve(guild.id, interaction.user.id, challenge_id, solution)

        xp_award = CHALLENGE_XP.get(ch["difficulty"], 50)
        badges = []
        engagement = self.bot.get_cog("Engagement")
        if fresh and engagement is not None:
            from bot.utils.progression import BADGES

            await engagement.grant_xp(guild, interaction.user, xp_award)
            if first_ever and await db.award_badge(guild.id, interaction.user.id, "first_solve"):
                badges.append("first_solve")
            new_count = await db.user_solve_count(guild.id, interaction.user.id)
            if new_count >= 10 and await db.award_badge(guild.id, interaction.user.id, "challenge_10"):
                badges.append("challenge_10")
        elif fresh:
            row = await db.get_member_xp(guild.id, interaction.user.id)
            await db.update_member_xp(
                guild.id, interaction.user.id, xp=row["xp"] + xp_award, level=level_from_xp_safe(row["xp"] + xp_award),
                streak=row["streak"], best_streak=row["best_streak"], last_active_day=row["last_active_day"],
            )

        badge_line = " ".join(BADGES.get(b, ("🏅",))[0] for b in badges) if badges else ""
        e = ui_kit.success_embed(
            "✅ Challenge Accepted!",
            (
                f"**{ch['title']}** marked as solved.\n"
                f"**Reward:** `+{xp_award} XP`\n\n"
                "Staff may review your write-up in `/challenge review`."
                + (f"\n\nNew badge(s): {badge_line}" if badge_line else "")
            ),
        )
        await interaction.followup.send(embed=e, ephemeral=True)

    # ── Browsing ─────────────────────────────────────────────────────────────
    @app_commands.command(name="challenge", description="Browse today's coding challenge.")
    @app_commands.guild_only()
    async def challenge_today(self, interaction: discord.Interaction) -> None:
        """Daily deterministic pick."""
        ordinal = date.today().toordinal()
        ch = await db.challenge_by_ordinal(ordinal)
        if not ch:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Bank Empty", "No challenges are loaded yet."), ephemeral=True
            )
            return
        total = await db.count_challenges()
        solved = await db.has_solved(interaction.guild.id, interaction.user.id, ch["id"]) if interaction.guild else False
        marker = "✅ *You've solved this one!*" if solved else ""
        e = challenge_embed(ch, index=f"Daily ({ordinal % total + 1}/{total})")
        e.description = (e.description or "") + (f"\n\n{marker}" if marker else "")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="challenge_random", description="Get a random coding challenge.")
    @app_commands.describe(difficulty="Filter by difficulty (optional)")
    @app_commands.choices(difficulty=[
        app_commands.Choice(name="Easy", value="Easy"),
        app_commands.Choice(name="Medium", value="Medium"),
        app_commands.Choice(name="Hard", value="Hard"),
    ])
    @app_commands.guild_only()
    async def challenge_random(self, interaction: discord.Interaction, difficulty: Optional[app_commands.Choice[str]] = None) -> None:
        ch = await db.random_challenge(difficulty.value if difficulty else None)
        if not ch:
            await interaction.response.send_message(
                embed=ui_kit.error_embed("Nothing Found", "No problems match that filter."), ephemeral=True
            )
            return
        await interaction.response.send_message(embed=challenge_embed(ch, index="Random"))

    @app_commands.command(name="challenge_show", description="View a specific problem by ID.")
    @app_commands.guild_only()
    async def challenge_show(self, interaction: discord.Interaction, problem_id: int) -> None:
        ch = await db.get_challenge(problem_id)
        if not ch:
            await interaction.response.send_message(embed=ui_kit.error_embed("Not Found"), ephemeral=True)
            return
        await interaction.response.send_message(embed=challenge_embed(ch))

    @app_commands.command(name="challenge_hint", description="Reveal a hint for a problem (ephemeral).")
    @app_commands.describe(problem_id="Which problem")
    @app_commands.guild_only()
    async def challenge_hint(self, interaction: discord.Interaction, problem_id: int) -> None:
        ch = await db.get_challenge(problem_id)
        if not ch or not ch["hints"]:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🤫 No Hints", "This problem has no hints — you got this!"), ephemeral=True
            )
            return

        key = (interaction.user.id, problem_id)
        idx = self._hint_index.get(key, 0)
        if idx >= len(ch["hints"]):
            self._hint_index.pop(key, None)
            idx = 0

        e = ui_kit.info_embed(
            f"💡 Hint {idx + 1}/{len(ch['hints'])} — {ch['title']}",
            ch["hints"][idx],
        )
        e.set_footer(text="Run again for the next hint")
        self._hint_index[key] = idx + 1
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ── Solving ──────────────────────────────────────────────────────────────
    @app_commands.command(name="challenge_submit", description="Submit your solution to a problem (honor system).")
    @app_commands.describe(problem_id="Problem ID", approach="Short description of your approach")
    @app_commands.guild_only()
    async def challenge_submit(self, interaction: discord.Interaction, problem_id: int, approach: str) -> None:
        ch = await db.get_challenge(problem_id)
        if not ch:
            await interaction.response.send_message(embed=ui_kit.error_embed("Not Found"), ephemeral=True)
            return
        modal = ChallengeSubmitModal(self, problem_id, ch["title"], ch["difficulty"])
        await interaction.response.send_modal(modal)

    @app_commands.command(name="challenge_stats", description="Your personal solving progress.")
    @app_commands.guild_only()
    async def challenge_stats(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        total = await db.count_challenges()
        mine = await db.user_solve_count(interaction.guild.id, interaction.user.id)
        breakdown = await db.difficulty_breakdown(interaction.guild.id, interaction.user.id)

        bar_len = 14
        filled = round((mine / total) * bar_len) if total else 0
        e = ui_kit.info_embed(
            f"🧩 {interaction.user.display_name}'s Progress",
            (
                f"`{'▰' * filled}{'▱' * (bar_len - filled)}` **{mine}/{total}** problems solved\n\n"
                f"🟢 Easy: `{breakdown.get('Easy', 0)}`\n"
                f"🟡 Medium: `{breakdown.get('Medium', 0)}`\n"
                f"🔴 Hard: `{breakdown.get('Hard', 0)}`"
            ),
            guild=interaction.guild,
        )
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="challenge_leaderboard", description="Top problem solvers in this server.")
    @app_commands.guild_only()
    async def challenge_leaderboard(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        rows = await db.top_solvers(interaction.guild.id, limit=10)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("🧩 No Solves Yet", "Be the first — `/challenge today`!"), ephemeral=True
            )
            return
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = "\n".join(
            f"{medals.get(i, f'`#{i}`')} <@{r['user_id']}> — **{r['solves']}** solved" for i, r in enumerate(rows, start=1)
        )
        await interaction.response.send_message(embed=ui_kit.info_embed("🏆 Challenge Leaderboard", lines))

    # ── Staff ────────────────────────────────────────────────────────────────
    @app_commands.command(name="challenge_add", description="Add a problem to the bank (staff).")
    @app_commands.describe(title="Problem title", difficulty="Difficulty tier", tags="Comma-separated topics")
    @app_commands.choices(difficulty=[
        app_commands.Choice(name="Easy", value="Easy"),
        app_commands.Choice(name="Medium", value="Medium"),
        app_commands.Choice(name="Hard", value="Hard"),
    ])
    @app_commands.checks.has_permissions(manage_guild=True)
    async def challenge_add(
        self,
        interaction: discord.Interaction,
        title: str,
        difficulty: app_commands.Choice[str],
        tags: Optional[str] = "general",
    ) -> None:
        await interaction.response.send_modal(ChallengeAddModal(title, difficulty.value, tags))

    @app_commands.command(name="challenge_review", description="Review recent submissions (staff).")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def challenge_review(self, interaction: discord.Interaction) -> None:
        rows = await db.recent_submissions(limit=10)
        if not rows:
            await interaction.response.send_message(
                embed=ui_kit.info_embed("📋 No Submissions"), ephemeral=True
            )
            return
        lines = []
        for r in rows:
            excerpt = (r["solution"][:80] + "…") if len(r["solution"]) > 80 else r["solution"]
            lines.append(f"`#{r['challenge_id']}` **{r['challenge_title']}** (`{r['difficulty']}`)\n> <@{r['user_id']}>: {excerpt}")
        await interaction.response.send_message(
            embed=ui_kit.info_embed("📋 Recent Submissions", "\n\n".join(lines)[:4000]), ephemeral=True
        )


def level_from_xp_safe(xp: int) -> int:
    from bot.utils.progression import level_from_xp

    return level_from_xp(xp)


async def setup(bot: commands.Bot) -> None:
    """Register Challenges cog."""
    await bot.add_cog(Challenges(bot))
