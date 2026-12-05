"""Unit tests for optional scopes and signing in from a headless machine (R1.2, R3)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from iobox.auth_policy import ConsentOptions
from iobox.modes import GMAIL_SETTINGS_SCOPE, get_google_scopes
from iobox.providers.google import auth as gauth
from iobox.providers.google.auth import GoogleAuth

GMAIL_RO = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_MODIFY = "https://www.googleapis.com/auth/gmail.modify"
GMAIL_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
CAL = "https://www.googleapis.com/auth/calendar"
FLOW = "iobox.providers.google.auth.InstalledAppFlow.from_client_secrets_file"

runner = CliRunner()


def _write_token(home: Path, account: str, tier: str, scopes: list[str]) -> Path:
    path = home / "tokens" / account / f"token_{tier}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "token": "access",
                "refresh_token": "refresh",
                "client_id": "cid",
                "client_secret": "secret",
                "scopes": scopes,
                "expiry": "2099-01-01T00:00:00Z",
            }
        )
    )
    return path


@pytest.fixture
def no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GMAIL_TOKEN_FILE", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.delenv("SSH_TTY", raising=False)


@pytest.fixture
def client_file(tmp_path: Path) -> Path:
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "secret"}}))
    return path


@pytest.fixture
def interactive():
    from iobox.auth_policy import set_interactive_auth

    def _set(options: ConsentOptions | None = None) -> None:
        set_interactive_auth(True, options)

    yield _set
    set_interactive_auth(False)


class TestFilterScope:
    def test_standard_mode_requests_settings_scope(self):
        assert GMAIL_SETTINGS_SCOPE in get_google_scopes(["email"], "standard")
        assert GMAIL_SETTINGS_SCOPE in get_google_scopes(["email"], "dangerous")

    def test_readonly_mode_does_not(self):
        assert GMAIL_SETTINGS_SCOPE not in get_google_scopes(["email", "calendar"], "readonly")

    def test_old_standard_token_still_loads_without_consent(self, tmp_path, no_env):
        _write_token(tmp_path, "a", "standard", [GMAIL_MODIFY, GMAIL_COMPOSE, CAL])
        auth = GoogleAuth(
            "a", get_google_scopes(["email", "calendar"], "standard"), str(tmp_path), "standard"
        )
        with patch(FLOW) as flow:
            auth.get_credentials()
        flow.assert_not_called()
        assert auth.has_scope(GMAIL_SETTINGS_SCOPE) is False
        assert auth.has_scope(GMAIL_MODIFY) is True
        assert auth.has_scope(GMAIL_RO) is True  # implied by modify

    def test_new_token_has_settings_scope(self, tmp_path, no_env):
        _write_token(tmp_path, "a", "standard", [GMAIL_MODIFY, GMAIL_COMPOSE, GMAIL_SETTINGS_SCOPE])
        auth = GoogleAuth("a", get_google_scopes(["email"], "standard"), str(tmp_path), "standard")
        assert auth.has_scope(GMAIL_SETTINGS_SCOPE) is True

    def test_login_reconsents_for_missing_scope_and_keeps_others(
        self, tmp_path, client_file, no_env, interactive
    ):
        _write_token(tmp_path, "a", "standard", [GMAIL_MODIFY, GMAIL_COMPOSE, CAL])
        scopes = get_google_scopes(["email", "calendar"], "standard")
        new_creds = MagicMock(valid=True)
        new_creds.to_json.return_value = json.dumps({"token": "new"})
        interactive()
        with patch(FLOW) as flow:
            flow.return_value.run_local_server.return_value = new_creds
            auth = GoogleAuth("a", scopes, str(tmp_path), "standard", optional_scopes=())
            assert auth.get_credentials() is new_creds
        requested = flow.call_args.args[1]
        assert set(requested) == {GMAIL_MODIFY, GMAIL_COMPOSE, GMAIL_SETTINGS_SCOPE, CAL}
        assert flow.return_value.run_local_server.call_args.kwargs["prompt"] == "consent"


class TestReadonlyUsesStandardToken:
    """R3 check: a machine with only token_standard.json, running readonly, uses it."""

    def test_google_auth_readonly_tier_loads_standard_token(self, tmp_path, no_env):
        _write_token(tmp_path, "a", "standard", [GMAIL_MODIFY, GMAIL_COMPOSE])
        auth = GoogleAuth("a", get_google_scopes(["email"], "readonly"), str(tmp_path), "readonly")
        with patch(FLOW) as flow:
            auth.get_credentials()
        flow.assert_not_called()

    def test_status_counts_standard_token_for_readonly_account(self, tmp_path, monkeypatch):
        import iobox.space_config as sc

        monkeypatch.setattr(sc, "IOBOX_HOME", tmp_path)
        monkeypatch.setattr(sc, "TOKENS_DIR", tmp_path / "tokens")
        _write_token(tmp_path, "a@x.com", "standard", [GMAIL_MODIFY])
        entry = sc.ServiceEntry(
            number=1, service="google", account="a@x.com", scopes=["email"], mode="readonly"
        )
        assert sc.is_authenticated(entry)


class TestConsentFlows:
    def test_default_opens_a_browser_on_a_random_port(self):
        flow = MagicMock()
        gauth._run_flow(flow, ConsentOptions())
        kwargs = flow.run_local_server.call_args.kwargs
        assert kwargs["port"] == 0 and kwargs["open_browser"] is True
        assert kwargs["access_type"] == "offline"

    def test_fixed_port_prints_the_ssh_tunnel(self, capsys):
        flow = MagicMock()
        with patch("iobox.providers.google.auth.socket.gethostname", return_value="brisket"):
            gauth._run_flow(flow, ConsentOptions(no_browser=True, port=8765))
        kwargs = flow.run_local_server.call_args.kwargs
        assert kwargs["port"] == 8765 and kwargs["host"] == "localhost"
        assert kwargs["open_browser"] is False
        assert "ssh -N -L 8765:localhost:8765 brisket" in capsys.readouterr().err

    def test_paste_back_exchanges_the_code(self, capsys):
        flow = MagicMock()
        flow.authorization_url.return_value = ("https://accounts.google.com/o/oauth2/auth?x", "st8")
        pasted = f"{gauth.PASTE_REDIRECT_URI}?state=st8&code=4/abc&scope=x"
        with patch("builtins.input", return_value=pasted):
            creds = gauth._run_flow(flow, ConsentOptions(no_browser=True))
        assert flow.redirect_uri == gauth.PASTE_REDIRECT_URI
        flow.fetch_token.assert_called_once_with(code="4/abc")
        assert creds is flow.credentials
        flow.run_local_server.assert_not_called()
        assert "https://accounts.google.com/o/oauth2/auth?x" in capsys.readouterr().err
        assert flow.authorization_url.call_args.kwargs["prompt"] == "consent"

    @pytest.mark.parametrize(
        "pasted, error",
        [
            ("", "cancelled"),
            ("http://localhost:8085/?state=other&code=c", "state mismatch"),
            ("http://localhost:8085/?state=st8&error=access_denied", "access_denied"),
            ("http://localhost:8085/?state=st8", "no authorisation code"),
        ],
    )
    def test_bad_pastes_are_refused(self, pasted, error):
        with pytest.raises(ValueError, match=error):
            gauth._code_from_redirect(pasted, "st8")

    def test_bare_code_is_accepted(self):
        assert gauth._code_from_redirect("4/abc", "st8") == "4/abc"

    def test_consent_flow_uses_process_options(self, tmp_path, client_file, no_env, interactive):
        interactive(ConsentOptions(port=9000))
        creds = MagicMock(valid=True)
        creds.to_json.return_value = "{}"
        with patch(FLOW) as flow:
            flow.return_value.run_local_server.return_value = creds
            GoogleAuth("a", [GMAIL_RO], str(tmp_path), "readonly").get_credentials()
        assert flow.return_value.run_local_server.call_args.kwargs["port"] == 9000


class TestRemoteSession:
    def test_detects_ssh(self, monkeypatch):
        from iobox.auth_policy import in_remote_session

        monkeypatch.delenv("SSH_CONNECTION", raising=False)
        monkeypatch.delenv("SSH_TTY", raising=False)
        assert not in_remote_session()
        monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 5 6.7.8.9 22")
        assert in_remote_session()

    def test_ssh_session_defaults_to_no_browser(self, monkeypatch):
        from iobox.cli._space import _consent_options

        monkeypatch.setenv("SSH_TTY", "/dev/ttys001")
        assert _consent_options(False, None) == ConsentOptions(no_browser=True)
        # An explicit port means the person forwards the redirect instead.
        assert _consent_options(False, 9000) == ConsentOptions(port=9000)

    def test_local_session_keeps_the_browser(self, monkeypatch):
        from iobox.cli._space import _consent_options

        monkeypatch.delenv("SSH_CONNECTION", raising=False)
        monkeypatch.delenv("SSH_TTY", raising=False)
        assert _consent_options(False, None) == ConsentOptions()


class TestSpaceLoginCli:
    @pytest.fixture
    def space(self, tmp_path, monkeypatch, no_env):
        import iobox.space_config as sc
        from iobox.space_config import ServiceEntry, SpaceConfig, save_space, set_active_space

        home = tmp_path / "home"
        monkeypatch.setattr(sc, "IOBOX_HOME", home)
        monkeypatch.setattr(sc, "WORKSPACES_DIR", home / "workspaces")
        monkeypatch.setattr(sc, "TOKENS_DIR", home / "tokens")
        monkeypatch.setattr(sc, "ACTIVE_SPACE_FILE", home / "active_space")
        save_space(
            SpaceConfig(
                name="personal",
                services=[
                    ServiceEntry(
                        number=1,
                        service="google",
                        account="Tim@Example.com",
                        scopes=["email"],
                        mode="standard",
                        slug="tim",
                    ),
                    ServiceEntry(
                        number=2,
                        service="o365",
                        account="corp@example.com",
                        scopes=["email"],
                        mode="readonly",
                        slug="corp",
                    ),
                ],
            )
        )
        set_active_space("personal")

    def _login(self, args: list[str]):
        from iobox.cli import app

        with patch("iobox.cli._space._sign_in") as sign_in:
            result = runner.invoke(app, ["space", "login", *args])
        return result, sign_in

    def test_login_by_email_with_port(self, space):
        result, sign_in = self._login(["tim@example.com", "--port", "8765"])
        assert result.exit_code == 0, result.output
        entry, options = sign_in.call_args.args
        assert entry.number == 1
        assert options == ConsentOptions(port=8765)

    def test_login_no_browser(self, space):
        result, sign_in = self._login(["1", "--no-browser"])
        assert result.exit_code == 0, result.output
        assert sign_in.call_args.args[1] == ConsentOptions(no_browser=True)

    def test_port_out_of_range(self, space):
        result, sign_in = self._login(["1", "--port", "80"])
        assert result.exit_code == 1
        sign_in.assert_not_called()

    def test_google_sign_in_insists_on_every_scope(self, space):
        from iobox.cli._space import _sign_in
        from iobox.space_config import load_space

        entry = load_space("personal").services[0]
        with (
            patch("iobox.providers.google.auth.GoogleAuth") as auth_cls,
            patch("iobox.cli._space._google_authenticated_email", return_value=entry.account),
        ):
            _sign_in(entry, ConsentOptions(no_browser=True))
        assert auth_cls.call_args.kwargs["optional_scopes"] == ()
        assert GMAIL_SETTINGS_SCOPE in auth_cls.call_args.kwargs["scopes"]

    def test_o365_no_browser_uses_device_code(self, space):
        pytest.importorskip("O365")
        from iobox.cli._space import _sign_in
        from iobox.space_config import load_space

        entry = load_space("personal").services[1]
        with (
            patch("iobox.providers.o365.auth.MicrosoftAuth") as ms_cls,
            patch("iobox.cli._space._o365_authenticated_email", return_value=entry.account),
        ):
            _sign_in(entry, ConsentOptions(no_browser=True))
        assert ms_cls.call_args.kwargs["device_code"] is True
