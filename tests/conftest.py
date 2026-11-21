"""
Pytest configuration file with shared fixtures.

This module contains fixtures that can be used across multiple test files.
"""

import json
import os
from pathlib import Path

import pytest

# Captured at import, before any test patches HOME.
_REAL_IOBOX_HOME = Path.home() / ".iobox"
_REPO_TOKENS_DIR = Path(__file__).resolve().parent.parent / "tokens"

# Legacy env vars that redirect credential/token lookups; a developer's shell
# must not leak them into tests.
_LEAKY_ENV_VARS = (
    "CREDENTIALS_DIR",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GMAIL_TOKEN_FILE",
    "IOBOX_ACCOUNT",
    "IOBOX_PROVIDER",
    "IOBOX_MODE",
    "IOBOX_HOME",
    "IOBOX_GOOGLE_CLIENT_SECRETS",
)


def _snapshot(root: Path) -> list[str] | None:
    if not root.exists():
        return None
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


@pytest.fixture(scope="session", autouse=True)
def _real_state_untouched():
    """Fail the run if any test created/removed anything in real user state."""
    before = {p: _snapshot(p) for p in (_REAL_IOBOX_HOME, _REPO_TOKENS_DIR)}
    yield
    for path, snap in before.items():
        assert _snapshot(path) == snap, f"tests modified real state under {path}"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch):
    """Point HOME and every ~/.iobox path constant at a per-test temp dir."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    for var in _LEAKY_ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    import iobox.space_config as sc

    iobox_home = home / ".iobox"
    monkeypatch.setattr(sc, "IOBOX_HOME", iobox_home)
    monkeypatch.setattr(sc, "WORKSPACES_DIR", iobox_home / "workspaces")
    monkeypatch.setattr(sc, "TOKENS_DIR", iobox_home / "tokens")
    monkeypatch.setattr(sc, "INDEXES_DIR", iobox_home / "indexes")
    monkeypatch.setattr(sc, "ACTIVE_SPACE_FILE", iobox_home / "active_space")

    # The CLI and MCP server switch interactive sign-in off process-wide.
    from iobox.auth_policy import set_interactive_auth

    set_interactive_auth(True)
    yield home
    set_interactive_auth(True)


@pytest.fixture
def test_dir():
    """Return the path to the tests directory."""
    return Path(__file__).parent


@pytest.fixture
def fixtures_dir(test_dir):
    """Return the path to the fixtures directory."""
    return test_dir / "fixtures"


@pytest.fixture
def mock_credentials_file(fixtures_dir):
    """Create a mock credentials file for testing."""
    credentials = {
        "installed": {
            "client_id": "mock-client-id.apps.googleusercontent.com",
            "project_id": "mock-project-id",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_secret": "mock-client-secret",
            "redirect_uris": ["http://localhost"],
        }
    }

    credentials_path = fixtures_dir / "mock_credentials.json"
    with open(credentials_path, "w") as f:
        json.dump(credentials, f)

    yield credentials_path

    # Clean up after test
    if credentials_path.exists():
        os.remove(credentials_path)


@pytest.fixture
def mock_token_file(fixtures_dir):
    """Create a mock token file for testing."""
    token_data = {
        "token": "mock-token",
        "refresh_token": "mock-refresh-token",
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_id": "mock-client-id.apps.googleusercontent.com",
        "client_secret": "mock-client-secret",
        "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
        "expiry": "2025-04-23T00:00:00.000Z",
    }

    token_path = fixtures_dir / "mock_token.json"
    with open(token_path, "w") as f:
        json.dump(token_data, f)

    yield token_path

    # Clean up after test
    if token_path.exists():
        os.remove(token_path)


@pytest.fixture
def mock_env_variables(monkeypatch):
    """Set up mock environment variables for testing."""
    monkeypatch.setenv("CREDENTIALS_DIR", "./tests/fixtures")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "mock_credentials.json")
    monkeypatch.setenv("GMAIL_TOKEN_FILE", "mock_token.json")

    return {
        "CREDENTIALS_DIR": "./tests/fixtures",
        "GOOGLE_APPLICATION_CREDENTIALS": "mock_credentials.json",
        "GMAIL_TOKEN_FILE": "mock_token.json",
    }


@pytest.fixture
def mock_token_dir(tmp_path):
    """Create a temporary token directory structure for multi-profile tests."""
    tokens_dir = tmp_path / "tokens"
    tokens_dir.mkdir()

    def _make_account(account_name="default", tiers=None):
        """Create token files for an account.

        Args:
            account_name: The account directory name.
            tiers: dict mapping tier name to token JSON content, e.g.
                   {"readonly": '{"token": "ro"}', "standard": '{"token": "std"}'}
        """
        account_dir = tokens_dir / account_name
        account_dir.mkdir(exist_ok=True)
        if tiers:
            for tier, content in tiers.items():
                (account_dir / f"token_{tier}.json").write_text(content)
        return account_dir

    _make_account.base = tmp_path
    _make_account.tokens_dir = tokens_dir
    return _make_account


@pytest.fixture
def mock_gmail_service(mocker):
    """Create a mock Gmail API service for testing."""
    mock_service = mocker.MagicMock()
    mock_users = mocker.MagicMock()
    mock_messages = mocker.MagicMock()

    # Setup the chain: service.users().messages()
    mock_service.users.return_value = mock_users
    mock_users.messages.return_value = mock_messages

    # Setup profile mock
    mock_profile = mocker.MagicMock()
    mock_profile_response = {
        "emailAddress": "test@example.com",
        "messagesTotal": 100,
        "threadsTotal": 50,
    }
    mock_profile.execute.return_value = mock_profile_response
    mock_users.getProfile.return_value = mock_profile

    return mock_service
