"""
DevMate — GitHub Integration (Level 4, read-only).

- /github user <name>       profile card + top starred repos
- /github repo <owner/name> stars/forks/issues card
- /github issues /pulls     recent items for a repository
Uses the public REST API via aiohttp (bundled with discord.py).
Optional GITHUB_TOKEN env raises the rate limit to 5,000/hr.
"""

import logging
import os
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from bot.utils import ui_kit

logger = logging.getLogger("devmate.github")

API_BASE = "https://api.github.com"
_session: Optional[aiohttp.ClientSession] = None


def _get_token() -> Optional[str]:
    return os.getenv("GITHUB_TOKEN") or None


async def gh_get(path: str) -> tuple:
    """GET {API_BASE}{path}. Returns (status, json_or_error_message)."""
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession()

    headers = {"Accept": "application/vnd.github+json"}
    token = _get_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with _session.get(f"{API_BASE}{path}", headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status == 200:
                return 200, await resp.json()
            if resp.status == 404:
                return 404, "Not found — check the spelling."
            if resp.status in (403, 429):
                reset = resp.headers.get("X-RateLimit-Reset")
                msg = "GitHub rate limit hit."
                if reset:
                    from datetime import datetime, timezone

                    try:
                        ts = int(datetime.fromtimestamp(int(reset), tz=timezone.utc).timestamp())
                        msg += f" Resets <t:{ts}:R>."
                    except (ValueError, OSError):
                        pass
                if not token:
                    msg += "\n*Tip: a GITHUB_TOKEN env raises the limit to 5,000/hr.*"
                return resp.status, msg
            return resp.status, f"GitHub returned HTTP {resp.status}."
    except aiohttp.ClientError as err:
        logger.warning("GitHub request failed: %s", err)
        return 0, "Couldn't reach GitHub — try again shortly."


def error_card(message: str) -> discord.Embed:
    return ui_kit.error_embed("GitHub Error", message)


class Github(commands.Cog):
    """Read-only GitHub lookups."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    group = app_commands.Group(name="github", description="Look up GitHub users and repositories.")

    # ── user ─────────────────────────────────────────────────────────────────
    @group.command(name="user", description="Profile card for a GitHub user.")
    @app_commands.describe(username="GitHub username")
    async def github_user(self, interaction: discord.Interaction, username: str) -> None:
        await interaction.response.defer()
        status, data = await gh_get(f"/users/{username.strip()}")
        if status != 200:
            await interaction.followup.send(embed=error_card(str(data)), ephemeral=True)
            return

        e = ui_kit.info_embed(
            f"🐙 {data.get('name') or data.get('login')}",
            (data.get("bio") or "*No bio*")[:300],
        )
        e.set_thumbnail(url=data.get("avatar_url"))
        created = data.get("created_at", "")
        since_ts = int(__import__("datetime").datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()) if created else None

        fields = [
            ("📦 Public Repos", f"**{data.get('public_repos', 0)}**"),
            ("👥 Followers", f"**{data.get('followers', 0)}**"),
            ("➡️ Following", f"**{data.get('following', 0)}**"),
            ("📍 Location", data.get("location") or "—"),
            ("💼 Company", data.get("company") or "—"),
            ("🗓️ Joined", f"<t:{since_ts}:D>" if since_ts else "—"),
        ]
        for name, value in fields:
            e.add_field(name=name, value=value, inline=True)

        # Top 3 starred repos (second call)
        s2, repos = await gh_get(f"/users/{username.strip()}/repos?sort=pushed&per_page=100")
        if s2 == 200 and isinstance(repos, list):
            top = sorted(repos, key=lambda r: r.get("stargazers_count", 0), reverse=True)[:3]
            if top:
                lines = [
                    f"⭐ `{r.get('stargazers_count', 0)}` **[{r['name']}]({r['html_url']})** — {(r.get('description') or '')[:80]}"
                    for r in top
                ]
                e.add_field(name="🌟 Top Repositories", value="\n".join(lines)[:1024], inline=False)

        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Open Profile", url=data.get("html_url"), emoji="🔗"))
        await interaction.followup.send(embed=e, view=view)

    # ── repo ─────────────────────────────────────────────────────────────────
    @group.command(name="repo", description="Overview card for a repository (owner/name).")
    @app_commands.describe(repository="e.g. discord/discord-api-docs")
    async def github_repo(self, interaction: discord.Interaction, repository: str) -> None:
        await interaction.response.defer()
        repo_path = repository.strip().strip("/")
        status, data = await gh_get(f"/repos/{repo_path}")
        if status != 200:
            await interaction.followup.send(embed=error_card(str(data)), ephemeral=True)
            return

        topics = ", ".join(f"`{t}`" for t in (data.get("topics") or [])[:6])
        desc = f"{(data.get('description') or '*No description*')}\n\n{topics}"
        pushed = data.get("pushed_at", "")
        push_ts = None
        if pushed:
            from datetime import datetime

            try:
                push_ts = int(datetime.fromisoformat(pushed.replace("Z", "+00:00")).timestamp())
            except ValueError:
                push_ts = None

        e = discord.Embed(
            title=f"📂 {data.get('full_name', repo_path)}",
            description=desc,
            color=ui_kit.COLOR_PRIMARY,
        )
        e.add_field(name="⭐ Stars", value=f"**{data.get('stargazers_count', 0):,}**", inline=True)
        e.add_field(name="🍴 Forks", value=f"**{data.get('forks_count', 0):,}**", inline=True)
        e.add_field(name="🐛 Issues+PRs", value=f"**{data.get('open_issues_count', 0):,}**", inline=True)
        e.add_field(name="🧠 Language", value=data.get("language") or "—", inline=True)
        lic = data.get("license") or {}
        e.add_field(name="📜 License", value=(lic.get("spdx_id") or "—") if isinstance(lic, dict) else "—", inline=True)
        e.add_field(
            name="🕒 Last Push",
            value=f"<t:{push_ts}:R>" if push_ts else "—",
            inline=True,
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Open Repository", url=data.get("html_url"), emoji="🔗"))
        await interaction.followup.send(embed=e, view=view)

    # ── issues / pulls ───────────────────────────────────────────────────────
    async def _list_items(self, interaction: discord.Interaction, repository: str, kind: str, state: str) -> None:
        await interaction.response.defer()
        repo_path = repository.strip().strip("/")
        suffix = "issues" if kind == "issues" else "pulls"
        status, items = await gh_get(f"/repos/{repo_path}/{suffix}?state={state}&per_page=5&sort=created&direction=desc")
        if status != 200:
            await interaction.followup.send(embed=error_card(str(items)), ephemeral=True)
            return
        if not items:
            await interaction.followup.send(
                embed=ui_kit.info_embed(f"No open {'issues' if kind == 'issues' else 'pull requests'} 🎉")
            )
            return

        icon = "🐛" if kind == "issues" else "🔀"
        lines = []
        for it in items:
            labels = " ".join(f"`#{l['name']}`" for l in it.get("labels", [])[:3])
            lines.append(
                f"{icon} **[{it['number']}] [{it['title'][:60]}]({it['html_url']})**\n"
                f"by *{it['user']['login']}* {labels}".rstrip()
            )
        title = f"{icon} Latest Issues — {repo_path}" if kind == "issues" else f"🔀 Latest Pull Requests — {repo_path}"
        await interaction.followup.send(embed=ui_kit.info_embed(title, "\n\n".join(lines)[:4000]))

    @group.command(name="issues", description="Recent issues for a repository.")
    @app_commands.describe(repository="e.g. python/cpython", state="open or closed")
    @app_commands.choices(state=[app_commands.Choice(name="open", value="open"), app_commands.Choice(name="closed", value="closed")])
    async def github_issues(
        self,
        interaction: discord.Interaction,
        repository: str,
        state: Optional[app_commands.Choice[str]] = None,
    ) -> None:
        await self._list_items(interaction, repository, "issues", (state.value if state else "open"))

    @group.command(name="pulls", description="Recent pull requests for a repository.")
    @app_commands.describe(repository="e.g. discord/discord-api-docs", state="open or closed")
    @app_commands.choices(state=[app_commands.Choice(name="open", value="open"), app_commands.Choice(name="closed", value="closed")])
    async def github_pulls(
        self,
        interaction: discord.Interaction,
        repository: str,
        state: Optional[app_commands.Choice[str]] = None,
    ) -> None:
        await self._list_items(interaction, repository, "pulls", (state.value if state else "open"))

    async def cog_unload(self) -> None:
        global _session
        if _session and not _session.closed:
            await _session.close()
        _session = None


async def setup(bot: commands.Bot) -> None:
    """Register Github cog."""
    await bot.add_cog(Github(bot))
