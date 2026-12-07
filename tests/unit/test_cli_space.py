"""
Unit tests for `iobox space` command group.

All tests use typer.testing.CliRunner and monkeypatch path constants in
iobox.space_config so that no real ~/.iobox/ directories are touched.
OAuth calls are mocked — no real tokens are created.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from iobox.cli import app
from iobox.cli._space import _resolve_entry as _resolve_slot

runner = CliRunner()


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect all space_config path constants to tmp_path so tests don't
    touch the real ~/.iobox directory."""
    iobox_home = tmp_path / ".iobox"
    workspaces_dir = iobox_home / "workspaces"
    tokens_dir = iobox_home / "tokens"
    indexes_dir = iobox_home / "indexes"
    active_space_file = iobox_home / "active_space"

    monkeypatch.setattr("iobox.space_config.IOBOX_HOME", iobox_home)
    monkeypatch.setattr("iobox.space_config.WORKSPACES_DIR", workspaces_dir)
    monkeypatch.setattr("iobox.space_config.TOKENS_DIR", tokens_dir)
    monkeypatch.setattr("iobox.space_config.INDEXES_DIR", indexes_dir)
    monkeypatch.setattr("iobox.space_config.ACTIVE_SPACE_FILE", active_space_file)


@pytest.fixture
def mock_google_auth() -> Any:
    """Return a patcher that makes GoogleAuth.get_credentials() a no-op."""
    with patch("iobox.cli._space._authenticate_service_entry") as mock:
        mock.return_value = None
        yield mock


def _invoke(*args: str) -> Any:
    return runner.invoke(app, list(args))


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceCreate
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceCreate:
    def test_create_new_space(self) -> None:
        result = _invoke("space", "create", "personal")
        assert result.exit_code == 0
        assert "personal" in result.output

    def test_create_sets_active_when_first(self) -> None:
        result = _invoke("space", "create", "personal")
        assert result.exit_code == 0
        assert "active" in result.output.lower() or "set" in result.output.lower()

        from iobox.space_config import get_active_space

        assert get_active_space() == "personal"

    def test_create_does_not_overwrite_active_when_exists(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "create", "work")
        assert result.exit_code == 0

        from iobox.space_config import get_active_space

        # Active should still be "personal", not "work"
        assert get_active_space() == "personal"

    def test_create_duplicate_fails(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "create", "personal")
        assert result.exit_code != 0

    def test_create_writes_toml(self) -> None:
        _invoke("space", "create", "myspace")

        from iobox.space_config import WORKSPACES_DIR

        assert (WORKSPACES_DIR / "myspace.toml").exists()


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceList
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceList:
    def test_list_empty(self) -> None:
        result = _invoke("space", "list")
        assert result.exit_code == 0
        assert "No spaces" in result.output

    def test_list_shows_spaces(self) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "create", "work")
        result = _invoke("space", "list")
        assert result.exit_code == 0
        assert "personal" in result.output
        assert "work" in result.output

    def test_list_marks_active(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "list")
        assert result.exit_code == 0
        assert "active" in result.output


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceUse
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceUse:
    def test_use_existing_space(self) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "create", "work")
        result = _invoke("space", "use", "work")
        assert result.exit_code == 0
        assert "work" in result.output

        from iobox.space_config import get_active_space

        assert get_active_space() == "work"

    def test_use_nonexistent_fails(self) -> None:
        result = _invoke("space", "use", "nonexistent")
        assert result.exit_code != 0

    def test_use_shows_available_on_error(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "use", "nonexistent")
        assert "personal" in result.output


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceStatus
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceStatus:
    def test_status_no_active_space(self) -> None:
        result = _invoke("space", "status")
        assert result.exit_code == 0
        assert "No active space" in result.output

    def test_status_empty_space(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "status")
        assert result.exit_code == 0
        # Rich table should mention the space name
        assert "personal" in result.output

    def test_status_shows_service_session(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke(
            "space",
            "add",
            "google",
            "tim@gmail.com",
            "--email",
            "--calendar",
            "--read",
        )
        result = _invoke("space", "status")
        assert result.exit_code == 0
        assert "google" in result.output
        assert "tim@gmail.com" in result.output


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceAdd
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceAdd:
    def test_add_gmail_messages_only(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "google", "tim@gmail.com", "--email")
        assert result.exit_code == 0
        assert "signed in" in result.output
        mock_google_auth.assert_called_once()

    def test_add_gmail_with_calendar_and_drive(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        result = _invoke(
            "space",
            "add",
            "google",
            "tim@gmail.com",
            "--email",
            "--calendar",
            "--drive",
        )
        assert result.exit_code == 0
        assert "calendar" in result.output
        assert "drive" in result.output

    def test_add_outlook_messages_only(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "o365", "corp@company.com", "--email")
        assert result.exit_code == 0
        assert "signed in" in result.output

    def test_add_outlook_with_drive(self, mock_google_auth: Any) -> None:
        """FU-21: OneDrive is addable like the other o365 services."""
        _invoke("space", "create", "personal")
        result = _invoke(
            "space",
            "add",
            "o365",
            "corp@company.com",
            "--email",
            "--drive",
        )
        assert result.exit_code == 0, result.output
        assert "drive" in result.output

    def test_add_no_scopes_fails(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "google", "tim@gmail.com")
        assert result.exit_code != 0
        assert "--email, --calendar, --drive" in result.output

    def test_add_unknown_service_fails(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "yahoo", "tim@yahoo.com", "--email")
        assert result.exit_code != 0

    def test_add_without_active_space_fails(self) -> None:
        result = _invoke("space", "add", "google", "tim@gmail.com", "--email")
        assert result.exit_code != 0

    def test_add_saves_slot_to_toml(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")

        from iobox.space_config import load_space

        config = load_space("personal")
        assert len(config.services) == 1
        assert config.services[0].service == "google"
        assert config.services[0].account == "tim@gmail.com"

    def test_add_readonly_mode(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email", "--read")

        from iobox.space_config import load_space

        config = load_space("personal")
        assert config.services[0].mode == "readonly"

    def test_add_standard_mode_by_default(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")

        from iobox.space_config import load_space

        config = load_space("personal")
        assert config.services[0].mode == "standard"

    def test_add_assigns_incrementing_numbers(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        _invoke("space", "add", "google", "work@company.com", "--email")

        from iobox.space_config import load_space

        config = load_space("personal")
        assert config.services[0].number == 1
        assert config.services[1].number == 2

    def test_add_auth_failure_does_not_save(self) -> None:
        _invoke("space", "create", "personal")
        with patch(
            "iobox.cli._space._authenticate_service_entry", side_effect=Exception("auth error")
        ):
            result = _invoke("space", "add", "google", "tim@gmail.com", "--email")

        assert result.exit_code != 0

        from iobox.space_config import load_space

        config = load_space("personal")
        assert len(config.services) == 0

    def test_add_duplicate_account_rejected(self, mock_google_auth: Any) -> None:
        """WS-04: the same (service, account) pair can't be added twice."""
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        mock_google_auth.reset_mock()

        result = _invoke("space", "add", "google", "Tim@Gmail.com", "--calendar")

        assert result.exit_code == 1
        assert "already exists" in result.output
        assert "iobox space login 1" in result.output
        assert "iobox space remove 1" in result.output
        mock_google_auth.assert_not_called()

        from iobox.space_config import load_space

        assert len(load_space("personal").services) == 1

    def test_add_same_account_different_service_allowed(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@company.com", "--email")
        result = _invoke("space", "add", "o365", "tim@company.com", "--email")
        assert result.exit_code == 0

        from iobox.space_config import load_space

        assert len(load_space("personal").services) == 2


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceLogin
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceLogin:
    def test_login_by_number(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        mock_google_auth.reset_mock()

        result = _invoke("space", "login", "1")
        assert result.exit_code == 0
        assert "Signed in" in result.output
        mock_google_auth.assert_called_once()

    def test_login_by_slug(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        mock_google_auth.reset_mock()

        result = _invoke("space", "login", "tim-gmail")
        assert result.exit_code == 0
        mock_google_auth.assert_called_once()

    def test_login_nonexistent_fails(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "login", "99")
        assert result.exit_code != 0


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceLogout
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceLogout:
    def test_logout_deletes_token(self, tmp_path: Path, mock_google_auth: Any) -> None:
        import iobox.space_config as sc

        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")

        # Create a fake token file
        token_dir = sc.IOBOX_HOME / "tokens" / "tim@gmail.com"
        token_dir.mkdir(parents=True, exist_ok=True)
        token_file = token_dir / "token_standard.json"
        token_file.write_text("{}")

        result = _invoke("space", "logout", "1")
        assert result.exit_code == 0
        assert not token_file.exists()

    def test_logout_deletes_o365_tokens(self, mock_google_auth: Any) -> None:
        import iobox.space_config as sc

        _invoke("space", "create", "personal")
        _invoke("space", "add", "o365", "corp@company.com", "--email")

        token_dir = sc.IOBOX_HOME / "tokens" / "corp@company.com"
        token_dir.mkdir(parents=True, exist_ok=True)
        current = token_dir / "microsoft_token.txt"
        legacy = token_dir / "o365_token.txt"
        current.write_text("{}")
        legacy.write_text("{}")

        result = _invoke("space", "logout", "1")
        assert result.exit_code == 0
        assert not current.exists()
        assert not legacy.exists()

    def test_logout_no_token_is_graceful(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        result = _invoke("space", "logout", "1")
        assert result.exit_code == 0


# ─────────────────────────────────────────────────────────────────────────────
# TestSpaceRemove
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceRemove:
    def test_remove_by_number_with_yes(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")

        result = _invoke("space", "remove", "1", "--yes")
        assert result.exit_code == 0
        assert "Removed" in result.output

        from iobox.space_config import load_space

        config = load_space("personal")
        assert len(config.services) == 0

    def test_remove_nonexistent_fails(self) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "remove", "99", "--yes")
        assert result.exit_code != 0


# ─────────────────────────────────────────────────────────────────────────────
# TestSlotResolution
# ─────────────────────────────────────────────────────────────────────────────


class TestSlotResolution:
    def _make_config(self) -> Any:
        from iobox.space_config import ServiceEntry, SpaceConfig

        return SpaceConfig(
            name="test",
            services=[
                ServiceEntry(
                    number=1,
                    service="google",
                    account="tim@gmail.com",
                    scopes=["email"],
                ),
                ServiceEntry(
                    number=2,
                    service="o365",
                    account="corp@company.com",
                    scopes=["email"],
                ),
            ],
        )

    def test_resolve_by_number(self) -> None:
        config = self._make_config()
        entry = _resolve_slot(config, "1")
        assert entry.number == 1

    def test_resolve_by_id(self) -> None:
        config = self._make_config()
        entry = _resolve_slot(config, "google-timgmailcom")
        assert entry.service == "google"

    def test_resolve_by_slug(self) -> None:
        config = self._make_config()
        entry = _resolve_slot(config, "tim-gmail")
        assert entry.account == "tim@gmail.com"

    def test_resolve_missing_number_raises(self) -> None:
        import typer as _typer

        config = self._make_config()
        with pytest.raises(_typer.Exit):
            _resolve_slot(config, "99")

    def test_resolve_missing_name_raises(self) -> None:
        import typer as _typer

        config = self._make_config()
        with pytest.raises(_typer.Exit):
            _resolve_slot(config, "nonexistent-slug")


# ─────────────────────────────────────────────────────────────────────────────
# TestAuthenticatedAccountVerification
# ─────────────────────────────────────────────────────────────────────────────


class TestAuthenticatedAccountVerification:
    """The account the user authenticates as must match the CLI argument."""

    def _make_entry(self, account: str = "tim@gmail.com") -> Any:
        from iobox.space_config import ServiceEntry

        return ServiceEntry(
            number=1,
            service="google",
            account=account,
            scopes=["email"],
            mode="standard",
        )

    def test_matching_account_passes(self) -> None:
        from iobox.cli._space import _verify_authenticated_account

        entry = self._make_entry("tim@gmail.com")
        # Should not raise.
        _verify_authenticated_account(entry, "tim@gmail.com")

    def test_match_is_case_insensitive(self) -> None:
        from iobox.cli._space import _verify_authenticated_account

        entry = self._make_entry("Tim@Gmail.com")
        _verify_authenticated_account(entry, "tim@gmail.com")

    def test_mismatch_raises_and_deletes_token(self) -> None:
        from iobox.cli._space import _verify_authenticated_account

        entry = self._make_entry("tim@gmail.com")
        with patch("iobox.cli._space._delete_token_files") as mock_delete:
            with pytest.raises(ValueError, match="does not match"):
                _verify_authenticated_account(entry, "someone-else@gmail.com")
        mock_delete.assert_called_once_with(entry)

    def test_undeterminable_account_warns_and_proceeds(self) -> None:
        from iobox.cli._space import _verify_authenticated_account

        entry = self._make_entry("tim@gmail.com")
        with patch("iobox.cli._space._delete_token_files") as mock_delete:
            # None email → cannot verify → must not raise or delete.
            _verify_authenticated_account(entry, None)
        mock_delete.assert_not_called()

    def test_space_add_rejects_mismatched_account(self) -> None:
        _invoke("space", "create", "personal")

        fake_auth = MagicMock()
        with (
            patch("iobox.providers.google.auth.GoogleAuth", return_value=fake_auth),
            patch(
                "iobox.cli._space._google_authenticated_email",
                return_value="wrong@gmail.com",
            ),
        ):
            result = _invoke("space", "add", "google", "tim@gmail.com", "--email")

        assert result.exit_code != 0
        assert "does not match" in result.output

        from iobox.space_config import load_space

        config = load_space("personal")
        assert len(config.services) == 0

    def test_space_add_accepts_matching_account(self) -> None:
        _invoke("space", "create", "personal")

        fake_auth = MagicMock()
        with (
            patch("iobox.providers.google.auth.GoogleAuth", return_value=fake_auth),
            patch(
                "iobox.cli._space._google_authenticated_email",
                return_value="tim@gmail.com",
            ),
        ):
            result = _invoke("space", "add", "google", "tim@gmail.com", "--email")

        assert result.exit_code == 0

        from iobox.space_config import load_space

        config = load_space("personal")
        assert len(config.services) == 1
        assert config.services[0].account == "tim@gmail.com"

    def test_o365_auth_uses_workspace_token_location_and_scopes(self) -> None:
        import iobox.space_config as sc
        from iobox.cli._space import _authenticate_service_entry
        from iobox.space_config import ServiceEntry

        entry = ServiceEntry(
            number=1,
            service="o365",
            account="corp@company.com",
            scopes=["email", "calendar"],
            mode="readonly",
        )
        with (
            patch("iobox.providers.o365.auth.MicrosoftAuth") as mock_auth_cls,
            patch("iobox.cli._space._o365_authenticated_email", return_value="corp@company.com"),
        ):
            _authenticate_service_entry(entry)

        kwargs = mock_auth_cls.call_args.kwargs
        assert kwargs["account"] == "corp@company.com"
        assert kwargs["credentials_dir"] == str(sc.IOBOX_HOME)
        assert kwargs["scopes"] == ["basic", "Mail.Read", "Calendars.Read"]
        assert kwargs["mode"] == "readonly"
        mock_auth_cls.return_value.get_account.assert_called_once()

    def test_google_email_probe_uses_gmail_profile(self) -> None:
        from iobox.cli._space import _google_authenticated_email

        auth = MagicMock()
        auth.get_service.return_value.users.return_value.getProfile.return_value.execute.return_value = {  # noqa: E501
            "emailAddress": "probed@gmail.com"
        }
        assert _google_authenticated_email(auth, ["email"]) == "probed@gmail.com"

    def test_google_email_probe_falls_back_to_drive(self) -> None:
        from iobox.cli._space import _google_authenticated_email

        auth = MagicMock()
        auth.get_service.return_value.about.return_value.get.return_value.execute.return_value = {
            "user": {"emailAddress": "drive-user@gmail.com"}
        }
        assert _google_authenticated_email(auth, ["drive"]) == "drive-user@gmail.com"

    def test_google_email_probe_returns_none_on_error(self) -> None:
        from iobox.cli._space import _google_authenticated_email

        auth = MagicMock()
        auth.get_service.side_effect = RuntimeError("api down")
        assert _google_authenticated_email(auth, ["email"]) is None


# ─────────────────────────────────────────────────────────────────────────────
# Validation and slug uniqueness wired into the CLI (SEC-09, WS-04, WS-09)
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceValidationInCli:
    def test_create_rejects_path_like_name(self) -> None:
        import iobox.space_config as sc

        result = _invoke("space", "create", "../../escaped")
        assert result.exit_code == 1
        assert "Error:" in result.output
        assert not (sc.IOBOX_HOME.parent / "escaped.toml").exists()

    def test_add_gives_colliding_account_a_unique_slug(self, mock_google_auth: Any) -> None:
        from iobox.space_config import load_space

        _invoke("space", "create", "personal")
        _invoke("space", "add", "google", "tim@gmail.com", "--email")
        result = _invoke("space", "add", "google", "tim@gmail.co.uk", "--email")

        assert result.exit_code == 0, result.output
        slugs = [s.slug for s in load_space("personal").services]
        assert slugs == ["tim-gmail", "tim-gmail-2"]

    def test_add_rejects_unsafe_account(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "google", "../../evil", "--email")
        assert result.exit_code == 1
        assert "Error:" in result.output
        mock_google_auth.assert_not_called()

    def test_status_reports_malformed_config_cleanly(self) -> None:
        import iobox.space_config as sc

        _invoke("space", "create", "personal")
        (sc.WORKSPACES_DIR / "personal.toml").write_text("[[services]]\nservice = 'gmail'\n")
        result = _invoke("space", "status")
        assert result.exit_code == 1
        assert "Error:" in result.output
        assert "Traceback" not in result.output


class TestO365Logout:
    def test_logout_readonly_keeps_standard_token(self, mock_google_auth: Any) -> None:
        import iobox.space_config as sc

        _invoke("space", "create", "personal")
        _invoke("space", "add", "o365", "corp@company.com", "--email", "--read")
        token_dir = sc.IOBOX_HOME / "tokens" / "corp@company.com"
        token_dir.mkdir(parents=True, exist_ok=True)
        readonly = token_dir / "microsoft_token_readonly.txt"
        standard = token_dir / "microsoft_token_standard.txt"
        readonly.write_text("{}")
        standard.write_text("{}")

        result = _invoke("space", "logout", "1")

        assert result.exit_code == 0
        assert not readonly.exists()
        assert standard.exists()


# ─────────────────────────────────────────────────────────────────────────────
# Modes, --space and logout
# ─────────────────────────────────────────────────────────────────────────────


class TestSpaceModes:
    def _space_with_gmail(self, mock_google_auth: Any, *extra: str) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "google", "tim@gmail.com", "--email", *extra)
        assert result.exit_code == 0, result.output

    def test_add_with_mode_dangerous(self, mock_google_auth: Any) -> None:
        self._space_with_gmail(mock_google_auth, "--mode", "dangerous")
        from iobox.space_config import load_space

        assert load_space("personal").services[0].mode == "dangerous"

    def test_add_rejects_unknown_mode(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        result = _invoke("space", "add", "google", "tim@gmail.com", "--email", "--mode", "god")
        assert result.exit_code == 1
        assert "Invalid mode" in result.output
        mock_google_auth.assert_not_called()

    def test_mode_change_same_tier_needs_no_login(self, mock_google_auth: Any) -> None:
        self._space_with_gmail(mock_google_auth)
        result = _invoke("space", "mode", "tim-gmail", "dangerous")
        assert result.exit_code == 0, result.output
        assert "standard → dangerous" in result.output
        assert "space login" not in result.output

    def test_mode_change_across_tiers_says_to_sign_in(self, mock_google_auth: Any) -> None:
        self._space_with_gmail(mock_google_auth)
        result = _invoke("space", "mode", "1", "readonly")
        assert "iobox space login 1" in result.output
        from iobox.space_config import load_space

        assert load_space("personal").services[0].mode == "readonly"

    def test_status_lists_slot_mode_and_sign_in_hint(self, mock_google_auth: Any) -> None:
        self._space_with_gmail(mock_google_auth)
        result = _invoke("space", "status")
        assert "google:tim@gmail.com" in result.output
        assert "tim-gmail" in result.output
        assert "not signed in" in result.output
        assert "iobox space login N" in result.output
        assert "credentials.json" in result.output

    def test_global_space_option_targets_another_space(self, mock_google_auth: Any) -> None:
        _invoke("space", "create", "personal")
        _invoke("space", "create", "work")
        result = _invoke("--space", "work", "space", "add", "google", "me@corp.com", "--email")
        assert result.exit_code == 0, result.output
        from iobox.space_config import load_space

        assert [s.account for s in load_space("work").services] == ["me@corp.com"]
        assert load_space("personal").services == []

    def test_logout_removes_legacy_microsoft_tokens(self, mock_google_auth: Any) -> None:
        import iobox.space_config as sc

        _invoke("space", "create", "personal")
        _invoke("space", "add", "o365", "corp@company.com", "--email")
        base = sc.TOKENS_DIR / "corp@company.com"
        base.mkdir(parents=True)
        for name in ("microsoft_token_standard.txt", "o365_token.txt"):
            (base / name).write_text("{}")
        result = _invoke("space", "logout", "1")
        assert "Token deleted" in result.output
        assert list(base.iterdir()) == []

    def test_sign_in_is_interactive_only_inside_login(self) -> None:
        from iobox.auth_policy import interactive_auth_allowed
        from iobox.cli import _space

        seen: list[bool] = []
        with patch.object(
            _space,
            "_sign_in",
            side_effect=lambda e, opts=None: seen.append(interactive_auth_allowed()),
        ):
            _space._authenticate_service_entry(MagicMock())
        assert seen == [True]
        assert interactive_auth_allowed() is False
