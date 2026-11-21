"""
Unit tests for the access modes module.
"""

import pytest

from iobox.modes import (
    CLI_COMMANDS_BY_MODE,
    MCP_TOOLS_BY_MODE,
    SCOPES_BY_MODE,
    AccessMode,
    get_mode_from_env,
    mode_allows,
    required_mode,
    tier_for_mode,
)


class TestAccessModeEnum:
    def test_enum_values(self):
        assert AccessMode.readonly.value == "readonly"
        assert AccessMode.standard.value == "standard"
        assert AccessMode.dangerous.value == "dangerous"

    def test_enum_from_string(self):
        assert AccessMode("readonly") is AccessMode.readonly
        assert AccessMode("standard") is AccessMode.standard
        assert AccessMode("dangerous") is AccessMode.dangerous


class TestScopesByMode:
    def test_readonly_has_readonly_scope(self):
        scopes = SCOPES_BY_MODE[AccessMode.readonly]
        assert "https://www.googleapis.com/auth/gmail.readonly" in scopes
        assert "https://www.googleapis.com/auth/gmail.modify" not in scopes

    def test_standard_has_modify_and_compose(self):
        scopes = SCOPES_BY_MODE[AccessMode.standard]
        assert "https://www.googleapis.com/auth/gmail.modify" in scopes
        assert "https://www.googleapis.com/auth/gmail.compose" in scopes

    def test_dangerous_same_scopes_as_standard(self):
        assert SCOPES_BY_MODE[AccessMode.dangerous] == SCOPES_BY_MODE[AccessMode.standard]


class TestCliCommandsByMode:
    def test_readonly_subset_of_standard(self):
        assert CLI_COMMANDS_BY_MODE[AccessMode.readonly] < CLI_COMMANDS_BY_MODE[AccessMode.standard]

    def test_standard_subset_of_dangerous(self):
        assert (
            CLI_COMMANDS_BY_MODE[AccessMode.standard] < CLI_COMMANDS_BY_MODE[AccessMode.dangerous]
        )

    def test_readonly_allows_reads_and_groups(self):
        cmds = CLI_COMMANDS_BY_MODE[AccessMode.readonly]
        for cmd in (
            "version",
            "search",
            "space",
            "email",
            "email search",
            "email save",
            "email draft",
            "email draft list",
            "events list",
            "files get",
        ):
            assert cmd in cmds, cmd

    @pytest.mark.parametrize(
        "cmd, lowest",
        [
            ("email label", AccessMode.standard),
            ("email untrash", AccessMode.standard),
            ("email draft create", AccessMode.standard),
            ("events rsvp", AccessMode.standard),
            ("files upload", AccessMode.standard),
            ("email send", AccessMode.dangerous),
            ("email forward", AccessMode.dangerous),
            ("email trash", AccessMode.dangerous),
            ("email draft send", AccessMode.dangerous),
            ("events delete", AccessMode.dangerous),
            ("files delete", AccessMode.dangerous),
        ],
    )
    def test_lowest_mode_per_write_command(self, cmd, lowest):
        assert required_mode(cmd, CLI_COMMANDS_BY_MODE) is lowest

    def test_legacy_top_level_commands_are_gone(self):
        cmds = CLI_COMMANDS_BY_MODE[AccessMode.dangerous]
        assert (
            not {"send", "save", "label", "trash", "auth-status", "draft-send", "workspace"} & cmds
        )


class TestMcpToolsByMode:
    def test_readonly_subset_of_standard(self):
        assert MCP_TOOLS_BY_MODE[AccessMode.readonly] < MCP_TOOLS_BY_MODE[AccessMode.standard]

    def test_standard_subset_of_dangerous(self):
        assert MCP_TOOLS_BY_MODE[AccessMode.standard] < MCP_TOOLS_BY_MODE[AccessMode.dangerous]

    def test_readonly_has_search_and_get(self):
        tools = MCP_TOOLS_BY_MODE[AccessMode.readonly]
        assert {"search_emails", "get_email", "auth_status", "search_workspace"} <= tools

    def test_readonly_excludes_writes(self):
        tools = MCP_TOOLS_BY_MODE[AccessMode.readonly]
        assert not {"send_email", "trash_email", "modify_labels", "untrash_email"} & tools

    def test_dangerous_only(self):
        standard = MCP_TOOLS_BY_MODE[AccessMode.standard]
        dangerous = MCP_TOOLS_BY_MODE[AccessMode.dangerous]
        for tool in (
            "send_email",
            "send_draft",
            "forward_email",
            "trash_email",
            "delete_file",
            "delete_event",
        ):
            assert tool in dangerous and tool not in standard, tool


class TestModeHelpers:
    @pytest.mark.parametrize(
        "granted, required, ok",
        [
            ("readonly", "readonly", True),
            ("readonly", "standard", False),
            ("standard", "readonly", True),
            ("standard", "dangerous", False),
            ("dangerous", "standard", True),
            (AccessMode.dangerous, AccessMode.dangerous, True),
        ],
    )
    def test_mode_allows(self, granted, required, ok):
        assert mode_allows(granted, required) is ok

    def test_required_mode_unknown_is_none(self):
        assert required_mode("nope", CLI_COMMANDS_BY_MODE) is None

    def test_tier_for_mode(self):
        assert tier_for_mode("readonly") == "readonly"
        assert tier_for_mode("standard") == "standard"
        assert tier_for_mode("dangerous") == "standard"


class TestGetModeFromEnv:
    def test_default_is_standard(self, monkeypatch):
        monkeypatch.delenv("IOBOX_MODE", raising=False)
        assert get_mode_from_env() == AccessMode.standard

    def test_reads_readonly(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "readonly")
        assert get_mode_from_env() == AccessMode.readonly

    def test_reads_dangerous(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")
        assert get_mode_from_env() == AccessMode.dangerous

    def test_case_insensitive(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "READONLY")
        assert get_mode_from_env() == AccessMode.readonly

    def test_invalid_raises(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "invalid")
        with pytest.raises(ValueError, match="Invalid IOBOX_MODE"):
            get_mode_from_env()
