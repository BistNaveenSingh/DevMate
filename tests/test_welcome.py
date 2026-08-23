"""
Tests for welcome greeting and default role assignment features.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from bot.events.welcome import (
    create_welcome_embed,
    find_default_role,
    get_default_role_names,
    resolve_welcome_channel,
)


def test_get_default_role_names_defaults():
    """Default fallback role names should include 'GrindLens user' and 'Member'."""
    with patch.dict("os.environ", {}, clear=True):
        names = get_default_role_names()
        assert "GrindLens user" in names
        assert "Member" in names


def test_get_default_role_names_from_env():
    """Environment variable DEFAULT_ROLE_NAME should split comma separated names."""
    with patch.dict("os.environ", {"DEFAULT_ROLE_NAME": "Pritam x 999, Developer, VIP"}):
        names = get_default_role_names()
        assert names == ["Pritam x 999", "Developer", "VIP"]


def test_find_default_role_by_id():
    """find_default_role should prioritize DEFAULT_ROLE_ID if present."""
    mock_guild = MagicMock(spec=discord.Guild)
    mock_role = MagicMock(spec=discord.Role)
    mock_role.name = "CustomRole"
    mock_guild.get_role.return_value = mock_role

    with patch.dict("os.environ", {"DEFAULT_ROLE_ID": "123456"}):
        role = find_default_role(mock_guild)
        mock_guild.get_role.assert_called_once_with(123456)
        assert role == mock_role


def test_find_default_role_by_name():
    """find_default_role should match role by name case-insensitively."""
    mock_guild = MagicMock(spec=discord.Guild)
    mock_role_1 = MagicMock(spec=discord.Role)
    mock_role_1.name = "GrindLens User"
    mock_role_2 = MagicMock(spec=discord.Role)
    mock_role_2.name = "Admin"
    mock_guild.roles = [mock_role_2, mock_role_1]
    mock_guild.get_role.return_value = None

    with patch.dict("os.environ", {}, clear=True):
        role = find_default_role(mock_guild)
        assert role == mock_role_1


@pytest.mark.asyncio
async def test_create_welcome_embed_formatting():
    """Embed should contain matching title, member count, join date, and roles assigned."""
    mock_guild = MagicMock(spec=discord.Guild)
    mock_guild.name = "Pritam 999"
    mock_guild.member_count = 20534
    mock_guild.icon = None

    mock_member = MagicMock(spec=discord.Member)
    mock_member.mention = "<@1483409594918375497>"
    mock_member.joined_at = datetime(2026, 8, 21, 1, 34, tzinfo=timezone.utc)
    mock_member.display_avatar.url = "https://cdn.discordapp.com/avatars/123/abc.png"

    assigned_role = MagicMock(spec=discord.Role)
    assigned_role.name = "GrindLens user"

    with patch.dict("os.environ", {}, clear=True), patch(
        "bot.services.database.Database.get_guild_settings",
        new=AsyncMock(return_value={}),
    ):
        embed = await create_welcome_embed(mock_member, mock_guild, assigned_roles=[assigned_role])

    assert embed.title == "WELCOME TO PRITAM 999!"
    assert "<@1483409594918375497>" in embed.description
    assert "**Member Count:** 20534" in embed.description
    assert "**Joined:** 21 August 2026" in embed.description
    assert "**Roles Assigned**" in embed.description
    assert "`GrindLens user`" in embed.description
    assert embed.thumbnail.url == "https://cdn.discordapp.com/avatars/123/abc.png"
    assert "Powered by Pritam 999 • Member #20534" in embed.footer.text


def test_resolve_welcome_channel_system_channel():
    """Should use system_channel if bot has send permissions."""
    mock_guild = MagicMock(spec=discord.Guild)
    mock_channel = MagicMock(spec=discord.TextChannel)
    mock_channel.permissions_for.return_value.send_messages = True
    mock_guild.system_channel = mock_channel
    mock_guild.channels = [mock_channel]

    with patch.dict("os.environ", {}, clear=True):
        channel = resolve_welcome_channel(mock_guild)
        assert channel == mock_channel


@pytest.mark.asyncio
async def test_on_member_join_assigns_role_and_sends_embed():
    """on_member_join event listener should add role and send greeting embed."""
    from bot.events.welcome import Welcome

    mock_bot = MagicMock()
    cog = Welcome(mock_bot)

    mock_guild = MagicMock(spec=discord.Guild)
    mock_guild.name = "Test Guild"
    mock_guild.member_count = 100
    mock_guild.icon = None

    mock_role = MagicMock(spec=discord.Role)
    mock_role.name = "GrindLens user"
    mock_guild.roles = [mock_role]
    mock_guild.get_role.return_value = None

    mock_channel = MagicMock(spec=discord.TextChannel)
    mock_channel.permissions_for.return_value.send_messages = True
    mock_channel.send = AsyncMock()
    mock_guild.system_channel = mock_channel
    mock_guild.channels = [mock_channel]

    mock_member = MagicMock(spec=discord.Member)
    mock_member.guild = mock_guild
    mock_member.mention = "<@999>"
    mock_member.joined_at = datetime(2026, 8, 21, 12, 0, tzinfo=timezone.utc)
    mock_member.display_avatar.url = "https://cdn.discordapp.com/avatar.png"
    mock_member.add_roles = AsyncMock()

    with patch.dict("os.environ", {}, clear=True), patch(
        "bot.services.database.Database.get_guild_settings",
        new=AsyncMock(return_value={}),
    ):
        await cog.on_member_join(mock_member)

        mock_member.add_roles.assert_called_once_with(
            mock_role,
            reason="DevMate: Default role assigned on member join",
        )
        mock_channel.send.assert_called_once()
        call_kwargs = mock_channel.send.call_args[1]
        assert "embed" in call_kwargs
        assert "`GrindLens user`" in call_kwargs["embed"].description
