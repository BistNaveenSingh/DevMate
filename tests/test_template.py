"""
Tests for Template Service: Schema validation, color/permission parsing, and sample template integrity.
"""

import json
from pathlib import Path
import pytest
import discord

from bot.services.template_service import (
    TemplateService,
    parse_color,
    parse_permissions,
    parse_permission_overwrite,
)


def test_parse_color():
    """Test various color formats."""
    # Hex string
    assert parse_color("#FF0000").value == 0xFF0000
    assert parse_color("00FF00").value == 0x00FF00
    # Integer
    assert parse_color(0x0000FF).value == 0x0000FF
    # RGB tuple
    assert parse_color((255, 255, 0)).value == 0xFFFF00
    # Invalid fallback
    assert parse_color("invalid").value == 0


def test_parse_permissions():
    """Test permission flag parsing."""
    perms = parse_permissions({"administrator": True, "kick_members": True})
    assert perms.administrator is True
    assert perms.kick_members is True
    assert perms.ban_members is False

    # Bitfield int
    bitfield_perms = parse_permissions(8)  # Administrator bit
    assert bitfield_perms.administrator is True


def test_parse_permission_overwrite():
    """Test permission overwrite parsing."""
    overwrite = parse_permission_overwrite({"send_messages": False, "read_message_history": True})
    assert overwrite.send_messages is False
    assert overwrite.read_message_history is True
    assert overwrite.add_reactions is None


def test_validate_template_valid():
    """Valid template passes validation."""
    valid_data = {
        "name": "Test Server",
        "roles": [{"name": "Admin", "color": "#FF0000"}],
        "categories": [
            {
                "name": "General",
                "channels": [{"name": "chat", "type": "text"}],
            }
        ],
    }
    is_valid, msg = TemplateService.validate_template(valid_data)
    assert is_valid is True
    assert "Valid" in msg


def test_validate_template_invalid():
    """Invalid template formats fail with useful error messages."""
    assert TemplateService.validate_template("not a dict")[0] is False
    assert TemplateService.validate_template({"roles": "invalid"})[0] is False
    assert TemplateService.validate_template({"categories": 123})[0] is False


def test_sample_template_file_integrity():
    """Verify that sample_template.json exists and adheres to valid JSON schema."""
    sample_file = Path(__file__).parent.parent / "bot" / "utils" / "sample_template.json"
    assert sample_file.exists()

    with open(sample_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    is_valid, msg = TemplateService.validate_template(data)
    assert is_valid is True
    assert len(data.get("roles", [])) >= 3
    assert len(data.get("categories", [])) >= 3
