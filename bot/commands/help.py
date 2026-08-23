"""
/help — Categorized command browser.

Shows a compact overview embed plus a dropdown menu to browse each
category (Moderation, Community, Commerce, etc.).
"""

import discord
from discord import app_commands
from discord.ext import commands

from bot.utils import ui_kit

# Command name → (category, short purpose)
CATEGORIES: dict = {
    # Core
    "ping": ("🧭 Core", "Check bot latency"),
    "hello": ("🧭 Core", "Say hi to DevMate"),
    "help": ("🧭 Core", "Browse every command"),
    "setup": ("🧭 Core", "Open the setup dashboard"),
    "config": ("🧭 Core", "View current configuration"),
    "reset_config": ("🧭 Core", "Wipe server configuration"),
    "botinfo": ("🧭 Core", "Bot health & uptime"),

    # Moderation
    "ban": ("🛡️ Moderation", "Ban a member"),
    "unban": ("🛡️ Moderation", "Unban a user ID"),
    "kick": ("🛡️ Moderation", "Kick a member"),
    "timeout": ("🛡️ Moderation", "Temporarily mute a member"),
    "warn": ("🛡️ Moderation", "Issue a warning"),
    "warnings": ("🛡️ Moderation", "View member warnings"),
    "clearwarnings": ("🛡️ Moderation", "Clear member warnings"),
    "lock": ("🛡️ Moderation", "Lock a channel"),
    "unlock": ("🛡️ Moderation", "Unlock a channel"),
    "lockdown": ("🛡️ Moderation", "Lock all channels"),
    "unlockdown": ("🛡️ Moderation", "End lockdown"),
    "nick": ("🛡️ Moderation", "Change a nickname"),
    "role_all": ("🛡️ Moderation", "Give a role to everyone"),
    "channel_clear": ("🛡️ Moderation", "Bulk delete messages"),
    "channel_recreate": ("🛡️ Moderation", "Fresh clone of a channel"),

    # Security & Automation
    "setup_verification": ("🤖 Security & AutoMod", "Deploy verification panel"),
    "autoresponder_add": ("🤖 Security & AutoMod", "Add trigger reply"),
    "autoresponder_list": ("🤖 Security & AutoMod", "List trigger replies"),
    "autoresponder_delete": ("🤖 Security & AutoMod", "Remove trigger reply"),
    "sticky_set": ("🤖 Security & AutoMod", "Pin a sticky message"),
    "sticky_remove": ("🤖 Security & AutoMod", "Remove sticky message"),
    "setup_voice_generator": ("🤖 Security & AutoMod", "Join-to-Create voice hub"),

    # Tickets
    "ticket_panel": ("🎫 Tickets", "Deploy support panel"),

    # Community
    "giveaway_start": ("🎉 Community", "Launch a giveaway"),
    "giveaway_reroll": ("🎉 Community", "Reroll winners"),
    "giveaway_end": ("🎉 Community", "End a giveaway early"),
    "vouch_add": ("🎉 Community", "Vouch for a member"),
    "vouch_list": ("🎉 Community", "View member vouches"),
    "invites": ("🎉 Community", "Invite statistics"),
    "snipe": ("🎉 Community", "Last deleted message"),

    # Commerce
    "product_add": ("🛒 Commerce", "Add storefront item"),
    "product_edit": ("🛒 Commerce", "Edit storefront item"),
    "product_delete": ("🛒 Commerce", "Remove storefront item"),
    "product_list": ("🛒 Commerce", "Browse storefront"),
    "product_view": ("🛒 Commerce", "Item details"),
    "purchase": ("🛒 Commerce", "Buy an item"),
    "orders": ("🛒 Commerce", "Order history"),

    # Dev Challenges
    "challenge": ("🧠 Dev Challenges", "Today's coding problem"),
    "challenge_random": ("🧠 Dev Challenges", "Random problem"),
    "challenge_show": ("🧠 Dev Challenges", "Problem by ID"),
    "challenge_hint": ("🧠 Dev Challenges", "Progressive hints"),
    "challenge_submit": ("🧠 Dev Challenges", "Claim XP for a solve"),
    "challenge_stats": ("🧠 Dev Challenges", "Your solving progress"),
    "challenge_leaderboard": ("🧠 Dev Challenges", "Top solvers"),
    "challenge_add": ("🧠 Dev Challenges", "Add problem (staff)"),
    "challenge_review": ("🧠 Dev Challenges", "Audit submissions"),
    "github": ("🧠 Dev Challenges", "GitHub user/repo lookups"),
    "daily": ("🧠 Dev Challenges", "Daily LeetCode broadcaster"),

    # Utility
    "memberinfo": ("🧰 Utility", "Member details"),
    "avatar": ("🧰 Utility", "Full-size avatar"),
    "banner": ("🧰 Utility", "Profile banner"),
    "scan_link": ("🧰 Utility", "Phishing link scan"),
    "scan_attachment": ("🧰 Utility", "File safety scan"),
    "embed_builder": ("🧰 Utility", "Visual embed designer"),
    "embed_json": ("🧰 Utility", "Send embed via JSON"),
    "analytics": ("🧰 Utility", "Server statistics"),
    "testwelcome": ("🧰 Utility", "Preview welcome card"),
    "template": ("🧰 Utility", "Server template tools"),
}

OVERVIEW_ICONS = [
    "🧭 Core",
    "🛡️ Moderation",
    "🤖 Security & AutoMod",
    "🎫 Tickets",
    "🎉 Community",
    "🛒 Commerce",
    "🧠 Dev Challenges",
    "🧰 Utility",
]


def category_embed(guild: discord.Guild | None, category: str, tree) -> discord.Embed:
    """Build the embed listing every command in one category."""
    grouped: dict = {}
    for cmd in sorted(tree.get_commands(), key=lambda c: c.name):
        entry = CATEGORIES.get(cmd.name)
        cat = entry[0] if entry else "🧩 Other"
        if isinstance(cmd, app_commands.Group):
            subs = [f"`/{cmd.name} {sub.name}`" for sub in cmd.commands]
            grouped.setdefault(cat, []).append((f"/{cmd.name} group", ", ".join(subs)))
        elif cat == category:
            grouped.setdefault(cat, []).append((f"/{cmd.name}", entry[1] if entry else (cmd.description or "")))

    e = ui_kit.info_embed(category, "*Pick another category from the menu below.*", guild=guild)
    items = grouped.get(category) or grouped.get("🧩 Other") or []
    half = (len(items) + 1) // 2
    col1 = "\n".join(f"`{n}` — {d}" for n, d in items[:half])
    col2 = "\n".join(f"`{n}` — {d}" for n, d in items[half:])
    e.add_field(name="Commands", value=col1 or "*None*", inline=True)
    if col2:
        e.add_field(name="\u200b", value=col2, inline=True)
    return e


class HelpSelect(discord.ui.View):
    """Dropdown that swaps the help embed between categories."""

    def __init__(self, author: discord.abc.User, guild: discord.Guild | None, tree, start: str) -> None:
        super().__init__(timeout=180)
        self.author = author
        self.guild = guild
        self.tree = tree

        options = [
            discord.SelectOption(label=cat.split(" ", 1)[1], emoji=cat.split(" ", 1)[0], value=cat, default=(cat == start))
            for cat in OVERVIEW_ICONS
        ]
        self.select = discord.ui.Select(placeholder="Browse a category…", options=options)

        async def on_pick(interaction: discord.Interaction) -> None:
            chosen = self.select.values[0]
            for opt in self.select.options:
                opt.default = opt.value == chosen
            await interaction.response.edit_message(embed=category_embed(self.guild, chosen, self.tree), view=self)

        self.select.callback = on_pick
        self.add_item(self.select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("🔒 Run `/help` yourself to browse!", ephemeral=True)
            return False
        return True


class Help(commands.Cog):
    """Cog that provides the /help command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Show all available DevMate commands.")
    @app_commands.guild_only()
    async def help_command(self, interaction: discord.Interaction) -> None:
        """Overview card + category dropdown."""
        counts: dict = {}
        for cmd in self.bot.tree.get_commands():
            entry = CATEGORIES.get(cmd.name)
            cat = entry[0] if entry else "🧩 Other"
            counts[cat] = counts.get(cat, 0) + 1

        total_cmds = len([c for c in self.bot.tree.get_commands() if not isinstance(c, app_commands.Group)])
        e = ui_kit.info_embed(
            "📖 DevMate Command Center",
            f"**{total_cmds}+ slash commands** across every system.\n"
            "Use the dropdown below to explore each category.",
            guild=interaction.guild,
        )
        overview = "\n".join(f"{cat} • `{counts.get(cat, 0)}`" for cat in OVERVIEW_ICONS)
        e.add_field(name="Categories", value=overview, inline=False)
        ui_kit.brand_footer(e, interaction.guild, text=f"DevMate • {total_cmds} commands")

        view = HelpSelect(interaction.user, interaction.guild, self.bot.tree, OVERVIEW_ICONS[0])
        await interaction.response.send_message(embed=e, view=view)


async def setup(bot: commands.Bot) -> None:
    """Called by bot.load_extension() to register this cog."""
    await bot.add_cog(Help(bot))
