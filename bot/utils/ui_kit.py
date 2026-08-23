"""
DevMate UI Kit — shared design system.

Every cog imports from here so all embeds, colors, and footers share
one consistent, branded look across the entire bot.
"""

import discord

# ── Brand palette ────────────────────────────────────────────────────────────
COLOR_PRIMARY = discord.Color.from_rgb(88, 101, 242)    # Discord blurple
COLOR_SUCCESS = discord.Color.from_rgb(87, 242, 135)    # Mint green
COLOR_DANGER = discord.Color.from_rgb(237, 66, 69)      # Soft red
COLOR_WARNING = discord.Color.from_rgb(250, 166, 26)    # Amber
COLOR_INFO = discord.Color.from_rgb(52, 152, 219)       # Sky blue
COLOR_GOLD = discord.Color.from_rgb(241, 196, 15)       # Prize gold
COLOR_NEUTRAL = discord.Color.from_rgb(88, 101, 242)    # Alias of primary

BRAND_NAME = "DevMate"

STATUS_ICONS = {
    "online": "🟢",
    "idle": "🟡",
    "dnd": "🔴",
    "offline": "⚫",
}


def brand_footer(embed: discord.Embed, guild: discord.Guild | None = None, text: str | None = None) -> discord.Embed:
    """Attach the standard DevMate footer (with server icon when available)."""
    label = text or BRAND_NAME
    icon_url = guild.icon.url if guild and guild.icon else None
    embed.set_footer(text=label, icon_url=icon_url)
    return embed


def success_embed(title: str, description: str = "", guild: discord.Guild | None = None) -> discord.Embed:
    """Green confirmation card."""
    e = discord.Embed(title=f"✅ {title}", description=description, color=COLOR_SUCCESS)
    return brand_footer(e, guild)


def error_embed(title: str, description: str = "", hint: str | None = None) -> discord.Embed:
    """Red failure card with an optional 'how to fix' hint line."""
    body = description
    if hint:
        body = f"{body}\n\n💡 *{hint}*"
    e = discord.Embed(title=f"❌ {title}", description=body, color=COLOR_DANGER)
    return brand_footer(e)


def warning_embed(title: str, description: str = "") -> discord.Embed:
    """Amber attention card."""
    e = discord.Embed(title=f"⚠️ {title}", description=description, color=COLOR_WARNING)
    return brand_footer(e)


def info_embed(title: str, description: str = "", guild: discord.Guild | None = None) -> discord.Embed:
    """Blue informational card."""
    e = discord.Embed(title=title, description=description, color=COLOR_INFO)
    return brand_footer(e, guild)


def panel_embed(
    guild: discord.Guild,
    title: str,
    description: str,
    emoji: str = "",
) -> discord.Embed:
    """
    Server-facing panel card (verification, tickets, etc.).
    Shows the server's own branding — not the bot's.
    """
    full_title = f"{emoji} {title}".strip()
    e = discord.Embed(title=full_title, description=description, color=COLOR_PRIMARY)
    if guild.icon:
        e.set_thumbnail(url=guild.icon.url)
    return brand_footer(e, guild)


def dashboard_embed(guild: discord.Guild, title: str, description: str, color: discord.Color | None = None) -> discord.Embed:
    """Admin-facing control-panel card with server thumbnail."""
    e = discord.Embed(title=title, description=description, color=color or COLOR_PRIMARY)
    if guild.icon:
        e.set_thumbnail(url=guild.icon.url)
    return brand_footer(e, guild)


def progress_bar(current: int, total: int, size: int = 10) -> str:
    """Render a textual progress bar: ▰▰▰▱▱▱ 3/6."""
    if total <= 0:
        ratio = 0.0
    else:
        ratio = max(0.0, min(1.0, current / total))
    filled = round(ratio * size)
    bar = "▰" * filled + "▱" * (size - filled)
    return f"{bar} {current}/{total}"


def status_line(label: str, enabled: bool) -> str:
    """Toggle-style config line: 'Invites: 🟢 On' / 'Spam: 🔴 Off'."""
    icon = "🟢" if enabled else "🔴"
    state = "On" if enabled else "Off"
    return f"**{label}:** {icon} {state}"


def yes_no(value: bool) -> str:
    return "✅ Yes" if value else "⬜ No"


def format_duration(seconds: int) -> str:
    """Humanize seconds → '2h 05m', '45s'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    hours, min_ = divmod(minutes, 60)
    days, hr = divmod(hours, 24)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hr:
        parts.append(f"{hr}h")
    if min_:
        parts.append(f"{min_:02d}m")
    if sec and not days and not hr:
        parts.append(f"{sec:02d}s")
    return " ".join(parts) or "0s"
