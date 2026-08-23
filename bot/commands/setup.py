"""
DevMate — Interactive Server Setup Wizard.

One /setup command opens an ephemeral admin dashboard with buttons and
dropdown pickers for every subsystem: verification, welcome, logging,
tickets, suggestions, and automod. Everything persists to guild_settings
in SQLite. Admins never need to copy channel/role IDs — they click.
"""

import logging
from typing import Any, Dict, Optional

import discord
from discord import app_commands
from discord.ext import commands

from bot.services.database import db
from bot.utils import ui_kit
from bot.utils.views import ConfirmView

logger = logging.getLogger("devmate.setup")


def gate(user: discord.abc.User):
    """Build an interaction_check that only lets the wizard owner click."""

    async def check(interaction: discord.Interaction) -> bool:
        if interaction.user.id != user.id:
            await interaction.response.send_message(
                "🔒 This control panel belongs to someone else. Run `/setup` yourself!",
                ephemeral=True,
            )
            return False
        return True

    return check


class HomeButton(discord.ui.Button):
    """Returns the wizard to the main dashboard."""

    def __init__(self, dashboard_view_factory) -> None:
        super().__init__(label="Dashboard", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
        self.dashboard_view_factory = dashboard_view_factory

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.dashboard_view_factory()
        view.message = self.view.message if self.view else None
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


# ═════════════════════════════════════════════════════════════════════════════
# Dashboard
# ═════════════════════════════════════════════════════════════════════════════
class SetupDashboardView(discord.ui.View):
    def __init__(self, user: discord.abc.User, guild: discord.Guild) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.message: Optional[discord.Message] = None
        self.interaction_check = gate(user)

    async def load_settings(self) -> Dict[str, Any]:
        return await db.get_guild_settings(self.guild.id)

    def build_embed(self, settings: Optional[Dict[str, Any]] = None, notice: str = "") -> discord.Embed:
        s = settings or {}
        desc = (
            "Configure every DevMate system below — just click.\n"
            "Each section uses dropdown menus, no IDs required."
        )
        if notice:
            desc = f"{notice}\n\n{desc}"

        e = ui_kit.dashboard_embed(self.guild, "⚙️ DevMate Control Center", desc)
        verify_on = bool(s.get("verify_role_id"))
        welcome_on = bool(s.get("welcome_channel_id"))
        logs_on = bool(s.get("log_channel_id"))
        tickets_on = bool(s.get("ticket_category_id") or s.get("staff_role_id"))
        sugg_on = bool(s.get("suggestions_channel_id"))

        e.add_field(name="🛡️ Verification", value=ui_kit.status_line("Configured", verify_on), inline=True)
        e.add_field(name="👋 Welcome", value=ui_kit.status_line("Configured", welcome_on), inline=True)
        e.add_field(name="📜 Logging", value=ui_kit.status_line("Enabled", logs_on), inline=True)
        e.add_field(name="🎫 Tickets", value=ui_kit.status_line("Configured", tickets_on), inline=True)
        e.add_field(name="💡 Suggestions", value=ui_kit.status_line("Board", sugg_on), inline=True)
        e.add_field(
            name="🤖 AutoMod",
            value=(
                f"{ui_kit.status_line('Invites', bool(s.get('automod_invites', 1)))}\n"
                f"{ui_kit.status_line('Phishing', bool(s.get('automod_phishing', 1)))}\n"
                f"{ui_kit.status_line('Anti-spam', bool(s.get('automod_spam', 1)))}"
            ),
            inline=True,
        )
        return e

    # ── Buttons ──────────────────────────────────────────────────────────────
    @discord.ui.button(label="Verification", emoji="🛡️", style=discord.ButtonStyle.primary)
    async def btn_verification(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = VerifyRoleStep(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Welcome", emoji="👋", style=discord.ButtonStyle.primary)
    async def btn_welcome(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = WelcomeChannelStep(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Logging", emoji="📜", style=discord.ButtonStyle.primary)
    async def btn_logging(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = LogChannelStep(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Tickets", emoji="🎫", style=discord.ButtonStyle.primary)
    async def btn_tickets(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = TicketCategoryStep(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Suggestions", emoji="💡", style=discord.ButtonStyle.primary)
    async def btn_suggestions(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = SuggestChannelStep(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="AutoMod", emoji="🤖", style=discord.ButtonStyle.primary)
    async def btn_automod(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        view = AutomodToggleView(self.user, self.guild, dashboard_factory=lambda: SetupDashboardView(self.user, self.guild))
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="View Config", emoji="📄", style=discord.ButtonStyle.success)
    async def btn_config(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        settings = await db.get_guild_settings(self.guild.id)
        e = config_summary_embed(self.guild, settings)
        await interaction.response.send_message(embed=e, ephemeral=True)


# ═════════════════════════════════════════════════════════════════════════════
# Step views
# ═════════════════════════════════════════════════════════════════════════════
def role_name(role: Optional[discord.Role]) -> str:
    return role.name if role else "Unknown"


class VerifyRoleStep(discord.ui.View):
    """Step 1 — pick the role granted on verification."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "🛡️ Verification — Step 1 of 2",
            "**Choose the role** members receive after clicking **Verify Now**.",
        )

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Select the verified member role…", row=0)
    async def pick_role(self, interaction: discord.Interaction, select: discord.ui.RoleSelect) -> None:
        role = select.values[0]
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                "❌ Pick a normal server role — not @everyone or a bot/integration role.",
                ephemeral=True,
            )
            return
        await db.set_guild_setting(self.guild.id, "verify_role_id", role.id)
        view = VerifyChannelStep(self.user, self.guild, role, self.dashboard_factory)
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


class VerifyChannelStep(discord.ui.View):
    """Step 2 — pick where the verification panel lives, then deploy."""

    def __init__(self, user, guild, role: discord.Role, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.role = role
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "🛡️ Verification — Step 2 of 2",
            f"Role **{role_name(self.role)}** saved.\n\n"
            "**Choose the channel** where the Verify Now panel should appear.",
        )

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Select the verification channel…", channel_types=[discord.ChannelType.text], row=0)
    async def pick_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        channel = select.values[0]
        await db.set_guild_setting(self.guild.id, "verify_channel_id", channel.id)

        e = ui_kit.dashboard_embed(
            self.guild,
            "🛡️ Verification Ready",
            f"Role: **{role_name(self.role)}**\nPanel channel: <#{channel.id}>\n\n"
            "Deploy the live **Verify Now** panel now?",
        )
        dash = self.dashboard_factory()
        view = DeployPanelView(self.user, self.guild, channel.id, dash, kind="verify")
        view.message = self.message
        await interaction.response.edit_message(embed=e, view=view)


class WelcomeChannelStep(discord.ui.View):
    """Welcome — pick greeting channel, then default role."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "👋 Welcome System — Step 1 of 2",
            "**Choose the channel** where welcome cards are posted.",
        )

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Select the welcome channel…", channel_types=[discord.ChannelType.text], row=0)
    async def pick_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        channel = select.values[0]
        await db.set_guild_setting(self.guild.id, "welcome_channel_id", channel.id)
        view = WelcomeRoleStep(self.user, self.guild, self.dashboard_factory)
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Skip role step", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="👋 Welcome channel saved.")
        await interaction.response.edit_message(embed=e, view=dash)


class WelcomeRoleStep(discord.ui.View):
    """Welcome — optional auto-role picker."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "👋 Welcome System — Step 2 of 2",
            "**Optionally choose a default role** assigned automatically when members join.",
        )

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Select the default member role…", row=0)
    async def pick_role(self, interaction: discord.Interaction, select: discord.ui.RoleSelect) -> None:
        role = select.values[0]
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                "❌ Pick a normal server role — not @everyone or a bot/integration role.",
                ephemeral=True,
            )
            return
        await db.set_guild_setting(self.guild.id, "default_role_name", role.name)
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice=f"👋 Welcome ready! New members get {role_name(role)}.")
        await interaction.response.edit_message(embed=e, view=dash)

    @discord.ui.button(label="Skip", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="👋 Welcome channel saved (no auto-role).")
        await interaction.response.edit_message(embed=e, view=dash)


class LogChannelStep(discord.ui.View):
    """Logging — audit-log channel then goodbye channel."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "📜 Logging — Step 1 of 2",
            "**Choose the audit-log channel.** Deleted messages, moderation actions,\n"
            "and security events will be posted here.",
        )

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Select the audit-log channel…", channel_types=[discord.ChannelType.text], row=0)
    async def pick_log(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        channel = select.values[0]
        await db.set_guild_setting(self.guild.id, "log_channel_id", channel.id)
        view = GoodbyeChannelStep(self.user, self.guild, self.dashboard_factory)
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Skip goodbye step", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="📜 Audit logging enabled.")
        await interaction.response.edit_message(embed=e, view=dash)


class GoodbyeChannelStep(discord.ui.View):
    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "📜 Logging — Step 2 of 2",
            "**Choose the farewell channel** for goodbye cards when members leave.",
        )

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Select the goodbye channel…", channel_types=[discord.ChannelType.text], row=0)
    async def pick_goodbye(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        channel = select.values[0]
        await db.set_guild_setting(self.guild.id, "goodbye_channel_id", channel.id)
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice=f"📜 Logging enabled — farewells go to <#{channel.id}>.")
        await interaction.response.edit_message(embed=e, view=dash)

    @discord.ui.button(label="Skip", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="📜 Logging enabled.")
        await interaction.response.edit_message(embed=e, view=dash)


class TicketCategoryStep(discord.ui.View):
    """Tickets — category then staff role."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "🎫 Tickets — Step 1 of 2",
            "**Choose the category** new private ticket channels are created under.",
        )

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        placeholder="Select the ticket category…",
        channel_types=[discord.ChannelType.category],
        row=0,
    )
    async def pick_category(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        category = select.values[0]
        await db.set_guild_setting(self.guild.id, "ticket_category_id", category.id)
        view = TicketStaffRoleStep(self.user, self.guild, self.dashboard_factory)
        view.message = self.message
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    @discord.ui.button(label="Skip staff step", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="🎫 Ticket category saved.")
        await interaction.response.edit_message(embed=e, view=dash)


class TicketStaffRoleStep(discord.ui.View):
    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "🎫 Tickets — Step 2 of 2",
            "**Choose your staff role.** Members with this role can see and manage every ticket.",
        )

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Select the support staff role…", row=0)
    async def pick_staff(self, interaction: discord.Interaction, select: discord.ui.RoleSelect) -> None:
        role = select.values[0]
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                "❌ Pick a normal server role — not @everyone or a bot/integration role.",
                ephemeral=True,
            )
            return
        await db.set_guild_setting(self.guild.id, "staff_role_id", role.id)
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice=f"🎫 Tickets ready — staff: {role_name(role)}.")
        await interaction.response.edit_message(embed=e, view=dash)

    @discord.ui.button(label="Skip", emoji="⏭", style=discord.ButtonStyle.secondary, row=4)
    async def skip(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="🎫 Ticket category saved (admins only for now).")
        await interaction.response.edit_message(embed=e, view=dash)


class SuggestChannelStep(discord.ui.View):
    """Suggestions — single picker for the board channel."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    def build_embed(self) -> discord.Embed:
        return ui_kit.dashboard_embed(
            self.guild,
            "💡 Suggestion Board",
            "**Choose the channel** where member suggestions are posted for voting.",
        )

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="Select the suggestions channel…", channel_types=[discord.ChannelType.text], row=0)
    async def pick_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect) -> None:
        channel = select.values[0]
        await db.set_guild_setting(self.guild.id, "suggestions_channel_id", channel.id)
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice=f"💡 Suggestions board set to <#{channel.id}>!")
        await interaction.response.edit_message(embed=e, view=dash)

    @discord.ui.button(label="Remove board", emoji="🗑️", style=discord.ButtonStyle.danger, row=4)
    async def remove_board(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await db.set_guild_setting(self.guild.id, "suggestions_channel_id", None)
        dash = self.dashboard_factory()
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice="💡 Suggestion board removed.")
        await interaction.response.edit_message(embed=e, view=dash)


class AutomodToggleView(discord.ui.View):
    """Per-feature automod switches."""

    def __init__(self, user, guild, dashboard_factory) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.dashboard_factory = dashboard_factory
        self.message = None
        self.interaction_check = gate(user)

    async def fetch(self) -> Dict[str, Any]:
        return await db.get_guild_settings(self.guild.id)

    def build_embed(self, settings: Optional[Dict[str, Any]] = None) -> discord.Embed:
        s = settings or {}
        e = ui_kit.dashboard_embed(
            self.guild,
            "🤖 AutoMod Shield",
            "Tap a shield to flip it on/off instantly.",
        )
        e.add_field(name="Filters", value=(
            f"{ui_kit.status_line('Invite blocker', bool(s.get('automod_invites', 1)))}\n"
            f"{ui_kit.status_line('Phishing filter', bool(s.get('automod_phishing', 1)))}\n"
            f"{ui_kit.status_line('Anti-spam flood', bool(s.get('automod_spam', 1)))}"
        ), inline=False)
        exempt = s.get("exempt_role_id")
        e.add_field(name="Exempt role", value=f"<@&{exempt}>" if exempt else "*None*", inline=True)
        return e

    def _sync_buttons(self, s: Dict[str, Any]) -> None:
        self.btn_invites.label = "Invites: On" if s.get("automod_invites", 1) else "Invites: Off"
        self.btn_invites.style = discord.ButtonStyle.success if s.get("automod_invites", 1) else discord.ButtonStyle.secondary
        self.btn_phishing.label = "Phishing: On" if s.get("automod_phishing", 1) else "Phishing: Off"
        self.btn_phishing.style = discord.ButtonStyle.success if s.get("automod_phishing", 1) else discord.ButtonStyle.secondary
        self.btn_spam.label = "Spam: On" if s.get("automod_spam", 1) else "Spam: Off"
        self.btn_spam.style = discord.ButtonStyle.success if s.get("automod_spam", 1) else discord.ButtonStyle.secondary

    async def _toggle(self, interaction: discord.Interaction, column: str) -> None:
        current = await db.get_guild_settings(self.guild.id)
        new_val = 0 if current.get(column, 1) else 1
        await db.set_guild_setting(self.guild.id, column, new_val)
        fresh = await db.get_guild_settings(self.guild.id)
        self._sync_buttons(fresh)
        await interaction.response.edit_message(embed=self.build_embed(fresh), view=self)

    @discord.ui.button(label="Invites: On", emoji="🚫", row=0)
    async def btn_invites(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, "automod_invites")

    @discord.ui.button(label="Phishing: On", emoji="🎣", row=0)
    async def btn_phishing(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, "automod_phishing")

    @discord.ui.button(label="Spam: On", emoji="🌊", row=0)
    async def btn_spam(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._toggle(interaction, "automod_spam")

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Exempt a staff/bot role from automod…", row=1)
    async def pick_exempt(self, interaction: discord.Interaction, select: discord.ui.RoleSelect) -> None:
        role = select.values[0]
        await db.set_guild_setting(self.guild.id, "exempt_role_id", role.id if not role.is_default() else None)
        fresh = await self.fetch()
        await interaction.response.edit_message(embed=self.build_embed(fresh), view=self)


class DeployPanelView(discord.ui.View):
    """Final confirmation that deploys a live public panel."""

    def __init__(self, user, guild, channel_id: int, dashboard_view, kind: str) -> None:
        super().__init__(timeout=600)
        self.user = user
        self.guild = guild
        self.channel_id = channel_id
        self.dashboard = dashboard_view
        self.kind = kind
        self.message = None
        self.interaction_check = gate(user)
        self.add_item(HomeButton(lambda: dashboard_view))

    @discord.ui.button(label="Deploy Panel Now", emoji="🚀", style=discord.ButtonStyle.success, row=0)
    async def deploy(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        channel = self.guild.get_channel(self.channel_id)
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("❌ That channel no longer exists.", ephemeral=True)
            return

        from bot.events.automod import VerificationButton  # lazy import avoids cycles

        if self.kind == "verify":
            settings = await db.get_guild_settings(self.guild.id)
            role_id = settings.get("verify_role_id")
            if not role_id:
                await interaction.response.send_message("❌ No verification role configured yet.", ephemeral=True)
                return
            e = ui_kit.panel_embed(
                self.guild,
                "Server Member Verification",
                (
                    f"Welcome to **{self.guild.name}**!\n\n"
                    "Click **Verify Now** below to unlock the server.\n\n"
                    f"• Grants: <@&{role_id}>\n"
                    "• Protects against raids & spam bots."
                ),
                emoji="🛡️",
            )
            await channel.send(embed=e, view=VerificationButton(role_id=int(role_id)))
        else:
            await interaction.response.send_message("❌ Unknown panel type.", ephemeral=True)
            return

        dash = self.dashboard
        settings = await db.get_guild_settings(self.guild.id)
        e = dash.build_embed(settings=settings, notice=f"🚀 Live panel deployed in <#{channel.id}>!")
        await interaction.response.edit_message(embed=e, view=dash)


# ═════════════════════════════════════════════════════════════════════════════
# Helpers + Cog commands
# ═════════════════════════════════════════════════════════════════════════════
def config_summary_embed(guild: discord.Guild, s: Dict[str, Any]) -> discord.Embed:
    e = ui_kit.info_embed(f"⚙️ Current Configuration — {guild.name}", "", guild=guild)

    def ch(cid) -> str:
        return f"<#{cid}>" if cid else "`not set`"

    def rl(rid) -> str:
        return f"<@&{rid}>" if rid else "`not set`"

    e.add_field(
        name="🛡️ Verification",
        value=f"Role: {rl(s.get('verify_role_id'))}\nPanel: {ch(s.get('verify_channel_id'))}",
        inline=True,
    )
    e.add_field(
        name="👋 Welcome",
        value=(f"Channel: {ch(s.get('welcome_channel_id'))}\n"
               f"Default role: `{s.get('default_role_name') or 'not set'}`"),
        inline=True,
    )
    e.add_field(
        name="📜 Logging",
        value=(f"Audit log: {ch(s.get('log_channel_id'))}\n"
               f"Farewells: {ch(s.get('goodbye_channel_id'))}"),
        inline=True,
    )
    e.add_field(
        name="🎫 Tickets",
        value=(f"Category: {ch(s.get('ticket_category_id'))}\n"
               f"Staff: {rl(s.get('staff_role_id'))}"),
        inline=True,
    )
    e.add_field(
        name="💡 Suggestions",
        value=f"Board: {ch(s.get('suggestions_channel_id'))}",
        inline=True,
    )
    e.add_field(name="🤖 AutoMod", value=(
        f"Invites: {'🟢' if s.get('automod_invites', 1) else '🔴'}  "
        f"Phishing: {'🟢' if s.get('automod_phishing', 1) else '🔴'}  "
        f"Spam: {'🟢' if s.get('automod_spam', 1) else '🔴'}\n"
        f"Exempt: {rl(s.get('exempt_role_id'))}"
    ), inline=False)
    return e


class SetupWizard(commands.Cog):
    """Interactive configuration hub."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="setup", description="Open the interactive DevMate setup dashboard.")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup_command(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        view = SetupDashboardView(interaction.user, interaction.guild)
        settings = await db.get_guild_settings(interaction.guild.id)
        embed = view.build_embed(settings=settings)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
        view.message = await interaction.original_response()

    @app_commands.command(name="config", description="Show DevMate's current configuration for this server.")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def config_command(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        settings = await db.get_guild_settings(interaction.guild.id)
        await interaction.response.send_message(embed=config_summary_embed(interaction.guild, settings), ephemeral=True)

    @app_commands.command(name="reset_config", description="Wipe all DevMate configuration for this server.")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def reset_config(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        e = ui_kit.warning_embed(
            "Reset Configuration?",
            "This clears **every** DevMate setting stored for this server:\n"
            "verification, welcome, logging, tickets, suggestions, and automod toggles.\n\n"
            "Panels already posted will stop working.",
        )
        view = ConfirmView(interaction.user)
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)
        await view.wait()

        if view.confirmed:
            await db.execute("DELETE FROM guild_settings WHERE guild_id = ?", (interaction.guild.id,))
            await interaction.followup.send(
                embed=ui_kit.success_embed("Configuration Reset", "Run `/setup` to configure things again."),
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    """Register SetupWizard cog."""
    await bot.add_cog(SetupWizard(bot))
