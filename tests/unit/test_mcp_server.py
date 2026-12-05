"""Tests for MCP server tools."""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Mock FastMCP so tests work without mcp package installed
mock_fastmcp_module = MagicMock()
mock_mcp_instance = MagicMock()
mock_mcp_instance.tool.return_value = lambda fn: fn  # decorator passes through
mock_fastmcp_module.FastMCP.return_value = mock_mcp_instance
sys.modules["mcp"] = MagicMock()
sys.modules["mcp.server"] = MagicMock()
sys.modules["mcp.server.fastmcp"] = mock_fastmcp_module

from iobox.mcp_server import (  # noqa: E402
    auth_status,
    batch_forward_emails,
    batch_modify_labels,
    batch_trash_emails,
    create_draft,
    create_event,
    create_folder,
    create_label,
    delete_draft,
    delete_event,
    delete_file,
    download_file,
    forward_email,
    get_email,
    get_emails,
    get_event,
    get_file,
    get_file_content,
    list_drafts,
    list_events,
    list_files,
    list_labels,
    list_provider_slots,
    list_workspaces,
    modify_labels,
    rsvp_event,
    save_email,
    save_emails_by_query,
    save_event,
    save_file,
    save_thread,
    search_emails,
    search_workspace,
    send_draft,
    send_email,
    set_active_workspace,
    trash_email,
    untrash_email,
    update_event,
    upload_file,
)
from iobox.workspace import NoWorkspaceError, ProviderSlot, Workspace  # noqa: E402

MODULE = "iobox.mcp_server._core"
EMAIL = "iobox.mcp_server._email_tools"
BATCH = "iobox.processing.batch_save"


def _ws_with(provider, name="personal", mode="dangerous"):
    """A workspace with one email slot holding *provider*."""
    from iobox.workspace import ProviderSlot, Workspace

    return Workspace(
        name="test",
        email_providers=[ProviderSlot(name=name, provider=provider, mode=mode)],
    )


@pytest.fixture(autouse=True)
def mcp_root(tmp_path, monkeypatch):
    """Confine every MCP filesystem path to a per-test root (never ~/iobox)."""
    root = tmp_path / "mcp-root"
    root.mkdir()
    monkeypatch.setenv("IOBOX_MCP_ROOT", str(root))
    monkeypatch.setenv("CREDENTIALS_DIR", str(tmp_path / "creds"))
    # Never read the developer's real ~/.iobox (active space, configs, tokens).
    import iobox.space_config as sc

    home = tmp_path / "iobox-home"
    monkeypatch.setattr(sc, "IOBOX_HOME", home)
    monkeypatch.setattr(sc, "WORKSPACES_DIR", home / "workspaces")
    monkeypatch.setattr(sc, "TOKENS_DIR", home / "tokens")
    monkeypatch.setattr(sc, "INDEXES_DIR", home / "indexes")
    monkeypatch.setattr(sc, "ACTIVE_SPACE_FILE", home / "active_space")
    return Path(os.path.realpath(root))


def _make_provider():
    """Build a mock GmailProvider with sensible defaults."""
    p = MagicMock()
    p.search_emails.return_value = []
    p.get_email_content.return_value = {
        "message_id": "m1",
        "subject": "Test",
        "from_": "x@y.com",
    }
    p.get_thread.return_value = []
    p.batch_get_emails.return_value = []
    p.send_message.return_value = {"message_id": "sent-1", "id": "sent-1"}
    p.forward_message.return_value = {"message_id": "fwd-1", "id": "fwd-1"}
    p.create_draft.return_value = {"id": "d1"}
    p.list_drafts.return_value = []
    p.send_draft.return_value = {"id": "sent-d1"}
    p.delete_draft.return_value = {"status": "deleted", "draft_id": "d1"}
    p.get_new_messages.return_value = None
    return p


# ---------------------------------------------------------------------------
# Search & Read
# ---------------------------------------------------------------------------


class TestSearchEmails:
    def test_basic_search(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}]
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
        ):
            result = search_emails("from:test@example.com", max_results=5, days=3)
        assert [(r["message_id"], r["slot"]) for r in result] == [("m1", "personal")]
        provider.search_emails.assert_called_once()
        call_query = provider.search_emails.call_args[0][0]
        assert call_query.text == "from:test@example.com"
        assert call_query.max_results == 5

    def test_search_with_dates(self):
        provider = _make_provider()
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
        ):
            result = search_emails(
                "subject:report",
                max_results=20,
                days=0,
                start_date="2024/01/01",
                end_date="2024/01/31",
            )
        assert result == []
        provider.search_emails.assert_called_once()

    def test_search_include_spam_trash(self):
        provider = _make_provider()
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
        ):
            search_emails("in:anywhere", include_spam_trash=True)
        call_query = provider.search_emails.call_args[0][0]
        assert call_query.include_spam_trash is True


class TestGetEmail:
    def test_get_email_html(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {
            "message_id": "m1",
            "subject": "Test",
            "from_": "x",
        }
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1")
        assert result["subject"] == "Test"
        provider.get_email_content.assert_called_once_with("m1", "text/html")

    def test_get_email_plain(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            get_email("m1", body="text")
        provider.get_email_content.assert_called_once_with("m1", "text/plain")

    def test_get_email_body_none_omits_body(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {
            "message_id": "m1",
            "from_": "x",
            "body": "<p>big html</p>",
            "content_type": "text/html",
            "attachments": [{"id": "a1", "filename": "r.pdf"}],
        }
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1", body="none")
        assert "body" not in result
        assert "content_type" not in result
        assert result["attachments"][0]["filename"] == "r.pdf"

    def test_get_email_markdown_converts_html(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {
            "message_id": "m1",
            "from_": "x",
            "body": "<p>Hello <b>world</b></p>",
            "content_type": "text/html",
        }
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1", body="markdown")
        assert result["content_type"] == "text/markdown"
        assert "Hello" in result["body"]
        assert "<p>" not in result["body"]

    def test_get_email_text_converts_html_only_body(self):
        """HTML-only emails (no text/plain part) must still yield plain text."""
        provider = _make_provider()
        provider.get_email_content.return_value = {
            "message_id": "m1",
            "from_": "x",
            "body": '<p>Hello <b>world</b> <a href="https://x.com">link</a></p>',
            "content_type": "text/html",
        }
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1", body="text")
        assert result["content_type"] == "text/plain"
        assert result["body"] == "Hello world link"

    def test_get_email_truncates_body(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {
            "message_id": "m1",
            "from_": "x",
            "body": "x" * 5000,
            "content_type": "text/plain",
        }
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1", body="text", max_body_chars=100)
        assert result["truncated"] is True
        assert result["body"].startswith("x" * 100)
        assert "truncated" in result["body"]

    def test_get_email_invalid_mode(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_email("m1", body="bogus")
        assert "error" in result


class TestGetEmails:
    def test_batch_headers_only(self):
        provider = _make_provider()
        provider.batch_get_emails.return_value = [
            {"message_id": "m1", "from_": "a@y.com", "subject": "A", "body": "hi"},
            {"message_id": "m2", "from_": "b@y.com", "subject": "B", "body": "yo"},
        ]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m2"])
        provider.batch_get_emails.assert_called_once_with(
            ["m1", "m2"], preferred_content_type="text/plain"
        )
        assert [r["message_id"] for r in result] == ["m1", "m2"]
        assert "body" not in result[0]  # default body="none"
        assert result[0]["from"] == "a@y.com"

    def test_batch_propagates_errors(self):
        provider = _make_provider()
        provider.batch_get_emails.return_value = [
            {"message_id": "m1", "from_": "a@y.com", "subject": "A"},
            {"message_id": "m2", "error": "Not found in batch response"},
        ]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m2"], body="text")
        assert result[1]["error"] == "Not found in batch response"

    def test_batch_invalid_mode(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1"], body="bogus")
        assert "error" in result[0]


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------


class TestSaveEmail:
    def test_save_single(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {"message_id": "m1", "from_": "x"}
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="/tmp/out/email.md"),
        ):
            result = save_email("m1", output_dir="out")
        assert result["markdown_path"] == "/tmp/out/email.md"
        assert result["attachments"] == []

    def test_save_plain_text(self):
        provider = _make_provider()
        provider.get_email_content.return_value = {"message_id": "m2", "from_": "x"}
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="/tmp/out/email.md"),
        ):
            save_email("m2", output_dir="out", prefer_html=False)
        provider.get_email_content.assert_called_once_with("m2", "text/plain")

    def test_save_with_attachments(self):
        email_data = {"message_id": "m3", "attachments": [{"filename": "f.pdf"}], "from_": "x"}
        provider = _make_provider()
        provider.get_email_content.return_value = email_data
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="/tmp/out/email.md"),
            patch(f"{EMAIL}.download_email_attachments") as mock_dl,
        ):
            mock_dl.return_value = {
                "downloaded_count": 1,
                "skipped_count": 0,
                "errors": [],
                "saved": [{"filename": "f.pdf", "path": "/tmp/out/attachments/m3/f.pdf"}],
            }
            result = save_email("m3", download_attachments=True, attachment_types="pdf,docx")
        mock_dl.assert_called_once()
        _, kwargs = mock_dl.call_args
        assert kwargs["download_fn"] == provider.download_attachment
        assert kwargs["attachment_filters"] == ["pdf", "docx"]
        assert kwargs["include_inline"] is False
        assert result["attachments"][0]["filename"] == "f.pdf"


class TestSaveThread:
    def test_save_thread(self):
        messages = [{"subject": "Thread Subject", "message_id": "m1", "from_": "x"}]
        provider = _make_provider()
        provider.get_thread.return_value = messages
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{EMAIL}.convert_thread_to_markdown", return_value="# Thread"),
            patch("builtins.open", MagicMock()),
        ):
            result = save_thread("t1", output_dir="out")
        assert "t1" in result
        assert result.endswith(".md")


class TestSaveEmailsByQuery:
    def test_no_results(self):
        provider = _make_provider()
        provider.search_emails.return_value = []
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
        ):
            result = save_emails_by_query("from:nobody@example.com")
        assert result["saved_count"] == 0

    def test_batch_save(self):
        search_results = [{"message_id": "m1"}, {"message_id": "m2"}]
        email_batch = [
            {"message_id": "m1", "subject": "A", "from_": "x"},
            {"message_id": "m2", "subject": "B", "from_": "x"},
        ]
        provider = _make_provider()
        provider.search_emails.return_value = search_results
        provider.batch_get_emails.return_value = email_batch
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{BATCH}.check_for_duplicates", return_value=[]),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="/tmp/out/email.md"),
        ):
            result = save_emails_by_query("in:inbox", max_results=2)
        assert result["saved_count"] == 2
        assert result["skipped_count"] == 0

    def test_batch_save_with_duplicates(self):
        search_results = [{"message_id": "m1"}, {"message_id": "m2"}]
        email_batch = [{"message_id": "m2", "subject": "B", "from_": "x"}]
        provider = _make_provider()
        provider.search_emails.return_value = search_results
        provider.batch_get_emails.return_value = email_batch
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{BATCH}.check_for_duplicates", return_value=["m1"]),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="/tmp/out/email.md"),
        ):
            result = save_emails_by_query("in:inbox")
        assert result["saved_count"] == 1
        assert result["skipped_count"] == 1


# ---------------------------------------------------------------------------
# Send & Forward
# ---------------------------------------------------------------------------


class TestSendEmail:
    def test_send_plain(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = send_email("bob@example.com", "Hello", "Body text")
        assert result["id"] == "sent-1"
        provider.send_message.assert_called_once_with(
            to="bob@example.com",
            subject="Hello",
            body="Body text",
            cc=None,
            bcc=None,
            content_type="plain",
            attachments=None,
        )

    def test_send_html(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            send_email("bob@example.com", "Hi", "<b>Bold</b>", html=True)
        _, kwargs = provider.send_message.call_args
        assert kwargs["content_type"] == "html"

    def test_send_with_cc_bcc(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            send_email("bob@example.com", "Hi", "Body", cc="cc@example.com", bcc="bcc@example.com")
        provider.send_message.assert_called_once_with(
            to="bob@example.com",
            subject="Hi",
            body="Body",
            cc="cc@example.com",
            bcc="bcc@example.com",
            content_type="plain",
            attachments=None,
        )

    def test_send_with_attachments(self, mcp_root):
        (mcp_root / "f.txt").write_text("x")
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            send_email("bob@example.com", "Hi", "See attached", attachments=["f.txt"])
        _, kwargs = provider.send_message.call_args
        assert kwargs["attachments"] == [str(mcp_root / "f.txt")]


class TestForwardEmail:
    def test_forward(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = forward_email("m1", "bob@example.com", note="FYI")
        assert result["id"] == "fwd-1"
        provider.forward_message.assert_called_once_with(
            message_id="m1", to="bob@example.com", comment="FYI"
        )

    def test_forward_no_note(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = forward_email("m2", "alice@example.com")
        assert result["id"] == "fwd-1"


class TestBatchForwardEmails:
    def test_batch_forward(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails("from:test@example.com", "bob@example.com", note="FYI")
        assert result["forwarded_count"] == 2
        assert provider.forward_message.call_count == 2

    def test_batch_forward_no_results(self):
        provider = _make_provider()
        provider.search_emails.return_value = []
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails("from:nobody@example.com", "bob@example.com")
        assert result["forwarded_count"] == 0

    def test_batch_forward_with_dates(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails(
                "subject:report",
                "bob@example.com",
                start_date="2024/01/01",
                end_date="2024/01/31",
            )
        assert result["forwarded_count"] == 1
        provider.search_emails.assert_called_once()
        call_query = provider.search_emails.call_args[0][0]
        assert call_query.text == "subject:report"


# ---------------------------------------------------------------------------
# Drafts
# ---------------------------------------------------------------------------


class TestDrafts:
    def test_create_draft(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_draft("bob@example.com", "Draft Subject", "Body")
        assert result["id"] == "d1"
        provider.create_draft.assert_called_once()

    def test_create_draft_html(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            create_draft("bob@example.com", "HTML Draft", "<b>Bold</b>", html=True)
        _, kwargs = provider.create_draft.call_args
        assert kwargs["content_type"] == "html"

    def test_list_drafts(self):
        provider = _make_provider()
        provider.list_drafts.return_value = [{"id": "d1", "subject": "Test"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = list_drafts(max_results=5)
        assert len(result) == 1
        provider.list_drafts.assert_called_once_with(max_results=5)

    def test_send_draft(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = send_draft("d1")
        assert result["id"] == "sent-d1"
        provider.send_draft.assert_called_once_with("d1")

    def test_delete_draft(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = delete_draft("d1")
        assert result["draft_id"] == "d1"
        provider.delete_draft.assert_called_once_with("d1")


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------


class TestLabelDiscovery:
    def test_list_labels(self):
        provider = _make_provider()
        provider.list_tags.return_value = {"INBOX": "INBOX", "Label_1": "Work"}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = list_labels()
        assert result == {"labels": {"INBOX": "INBOX", "Label_1": "Work"}}

    def test_create_label(self):
        provider = _make_provider()
        provider.create_tag.return_value = {"id": "Label_x", "name": "A/B/C"}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_label("A/B/C")
        provider.create_tag.assert_called_once_with("A/B/C")
        assert result == {"id": "Label_x", "name": "A/B/C"}

    def test_create_label_not_supported(self):
        provider = _make_provider()
        provider.create_tag.side_effect = NotImplementedError()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_label("X")
        assert "error" in result


class TestLabels:
    def test_modify_labels_star(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = modify_labels("m1", star=True)
        assert result == {"message_id": "m1", "status": "modified"}
        provider.set_star.assert_called_once_with("m1", True)

    def test_modify_labels_mark_read(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            modify_labels("m1", mark_read=True)
        provider.mark_read.assert_called_once_with("m1", True)

    def test_modify_labels_archive(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            modify_labels("m1", archive=True)
        provider.archive.assert_called_once_with("m1")

    def test_modify_labels_custom(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            modify_labels("m1", add_label="MyLabel")
        provider.add_tag.assert_called_once_with("m1", "MyLabel")

    def test_batch_modify_labels(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_modify_labels("in:inbox", star=True)
        assert result["modified_count"] == 2
        assert provider.set_star.call_count == 2

    def test_batch_modify_no_results(self):
        provider = _make_provider()
        provider.search_emails.return_value = []
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_modify_labels("from:nobody@example.com", mark_read=True)
        assert result["modified_count"] == 0


# ---------------------------------------------------------------------------
# Trash
# ---------------------------------------------------------------------------


class TestTrash:
    def test_trash(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = trash_email("m1")
        assert result["message_id"] == "m1"
        assert result["status"] == "trashed"
        provider.trash.assert_called_once_with("m1")

    def test_untrash(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = untrash_email("m1")
        assert result["message_id"] == "m1"
        assert result["status"] == "untrashed"
        provider.untrash.assert_called_once_with("m1")


class TestBatchTrashEmails:
    def test_batch_trash(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_trash_emails("from:spam@example.com", max_results=5, days=30)
        assert result["trashed_count"] == 2
        assert provider.trash.call_count == 2

    def test_batch_trash_no_results(self):
        provider = _make_provider()
        provider.search_emails.return_value = []
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_trash_emails("from:nobody@example.com")
        assert result["trashed_count"] == 0


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def _save_space(name, entries, active=False):
    """Write a workspace config into the test-isolated ~/.iobox."""
    import iobox.space_config as sc

    sc.save_space(sc.SpaceConfig(name=name, services=entries))
    if active:
        sc.set_active_space(name)


def _entry(account, service="google", scopes=("email",), number=1):
    from iobox.space_config import ServiceEntry

    return ServiceEntry(number=number, service=service, account=account, scopes=list(scopes))


def _give_token(entry):
    from iobox.space_config import token_file_for

    path = token_file_for(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")


class TestAuthStatus:
    def test_reports_per_service_from_cache_without_contacting_providers(self):
        authed = _entry("me@gmail.com", scopes=("email", "calendar"))
        missing = _entry("corp@example.com", service="o365", number=2)
        _give_token(authed)
        _save_space("personal", [authed, missing], active=True)
        with patch("iobox.providers.google.auth.InstalledAppFlow") as flow:
            result = auth_status()
        flow.assert_not_called()
        assert result["workspace"] == "personal"
        assert result["authenticated"] is False
        by_account = {s["account"]: s for s in result["services"]}
        assert by_account["me@gmail.com"]["authenticated"] is True
        assert by_account["me@gmail.com"]["slot"] == "me-gmail"
        assert by_account["corp@example.com"]["authenticated"] is False
        assert "slots" not in result
        assert "mode" in result

    def test_named_workspace_missing_returns_error(self):
        result = auth_status(workspace="typo")
        assert "typo" in result["error"]

    def test_no_workspace_returns_error(self):
        assert "iobox space create" in auth_status()["error"]

    def test_reports_readonly_mode(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "readonly")
        _save_space("personal", [_entry("me@gmail.com")], active=True)
        result = auth_status()
        assert result["mode"] == "readonly"
        assert result["available_write_ops"] is False
        assert result["available_send_ops"] is False
        assert "mode_hint" in result

    def test_reports_dangerous_mode(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")
        _save_space("personal", [_entry("me@gmail.com")], active=True)
        result = auth_status()
        assert result["mode"] == "dangerous"
        assert result["available_write_ops"] is True
        assert result["available_send_ops"] is True
        assert "mode_hint" not in result

    def test_live_checks_signed_in_slots_only(self):
        authed = _entry("me@gmail.com")
        missing = _entry("other@gmail.com", number=2)
        _give_token(authed)
        _save_space("personal", [authed, missing], active=True)
        with patch(
            "iobox.providers.google.email.GmailProvider.get_profile",
            return_value={"email": "me@gmail.com"},
        ) as profile:
            result = auth_status(live=True)
        assert profile.call_count == 1
        assert result["slots"]["me-gmail"] == {
            "authenticated": True,
            "account": "me@gmail.com",
            "error": None,
        }
        assert result["slots"]["other-gmail"]["authenticated"] is False
        assert "iobox space login" in result["slots"]["other-gmail"]["error"]

    def test_live_reports_provider_errors(self):
        entry = _entry("me@gmail.com")
        _give_token(entry)
        _save_space("personal", [entry], active=True)
        with patch(
            "iobox.providers.google.email.GmailProvider.get_profile",
            side_effect=RuntimeError("expired"),
        ):
            slot = auth_status(live=True)["slots"]["me-gmail"]
        assert slot == {"authenticated": False, "account": None, "error": "expired"}


# ---------------------------------------------------------------------------
# Workspace tools
# ---------------------------------------------------------------------------


def _make_workspace(events=None, files=None):
    """Build a Workspace with mock calendar/file providers and fan-out methods."""
    ws = Workspace(name="test")
    if events is not None:
        cal = MagicMock()
        cal.get_event.return_value = events[0] if events else {}
        ws.calendar_providers = [ProviderSlot(name="gcal", provider=cal, mode="dangerous")]
        ws.list_events = MagicMock(return_value=events)
    if files is not None:
        drive = MagicMock()
        drive.get_file.return_value = files[0] if files else {}
        drive.get_file_content.return_value = "file content"
        ws.file_providers = [ProviderSlot(name="gdrive", provider=drive, mode="dangerous")]
        ws.list_files = MagicMock(return_value=files)
    ws.search = MagicMock(return_value=[])
    return ws


class TestSearchWorkspace:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = search_workspace("Q4 planning")
        assert len(result) == 1
        assert "error" in result[0]

    def test_search_with_workspace(self):
        ws = _make_workspace()
        ws.search.return_value = [{"resource_type": "event", "title": "Q4 planning"}]
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = search_workspace("Q4 planning")
        assert len(result) == 1
        assert result[0]["title"] == "Q4 planning"

    def test_search_type_filter(self):
        ws = _make_workspace()
        ws.search.return_value = []
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            search_workspace("budget", types=["file"])
        ws.search.assert_called_once_with("budget", types=["file"], max_results_per_type=10)


class TestListEvents:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = list_events()
        assert len(result) == 1
        assert "error" in result[0]

    def test_list_events_basic(self):
        ws = _make_workspace(events=[{"id": "e1", "title": "Standup"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = list_events()
        assert len(result) == 1
        assert result[0]["title"] == "Standup"

    def test_list_events_with_provider_filter(self):
        ws = _make_workspace(events=[])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            list_events(provider="gcal")
        ws.list_events.assert_called_once()
        _, kwargs = ws.list_events.call_args
        assert kwargs["providers"] == ["gcal"]


class TestGetEvent:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = get_event("evt1")
        assert "error" in result

    def test_no_calendar_providers_returns_error(self):
        ws = Workspace(name="test")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_event("evt1")
        assert "error" in result

    def test_get_event_basic(self):
        ws = _make_workspace(events=[{"id": "evt1", "title": "Standup"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_event("evt1")
        assert result["id"] == "evt1"

    def test_get_event_unknown_provider(self):
        ws = _make_workspace(events=[{"id": "evt1", "title": "Standup"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_event("evt1", provider="nonexistent")
        assert "error" in result


class TestListFiles:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = list_files("Q4 report")
        assert len(result) == 1
        assert "error" in result[0]

    def test_list_files_basic(self):
        ws = _make_workspace(files=[{"id": "f1", "name": "report.pdf"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = list_files("report")
        assert len(result) == 1
        assert result[0]["name"] == "report.pdf"

    def test_list_files_with_provider_filter(self):
        ws = _make_workspace(files=[])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            list_files("budget", provider="gdrive")
        ws.list_files.assert_called_once()
        _, kwargs = ws.list_files.call_args
        assert kwargs["providers"] == ["gdrive"]


class TestGetFile:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = get_file("file1")
        assert "error" in result

    def test_no_file_providers_returns_error(self):
        ws = Workspace(name="test")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_file("file1")
        assert "error" in result

    def test_get_file_basic(self):
        ws = _make_workspace(files=[{"id": "file1", "name": "report.pdf"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_file("file1")
        assert result["id"] == "file1"

    def test_get_file_unknown_provider(self):
        ws = _make_workspace(files=[{"id": "file1", "name": "report.pdf"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_file("file1", provider="nonexistent")
        assert "error" in result


class TestGetFileContent:
    def test_no_workspace_returns_error(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = get_file_content("file1")
        assert "error" in result

    def test_get_file_content_basic(self):
        ws = _make_workspace(files=[{"id": "file1", "name": "notes.txt"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_file_content("file1")
        assert "content" in result
        assert result["content"] == "file content"

    def test_get_file_content_no_file_providers(self):
        ws = Workspace(name="test")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = get_file_content("file1")
        assert "error" in result


# ---------------------------------------------------------------------------
# Workspace: calendar writes
# ---------------------------------------------------------------------------


class TestSaveEvent:
    def test_save_event_success(self, tmp_path):
        ws = _make_workspace(events=[{"id": "e1", "title": "Standup"}])
        with (
            patch(f"{MODULE}._get_workspace", return_value=ws),
            patch(
                "iobox.processing.markdown.convert_event_to_markdown",
                return_value="# Event",
            ),
        ):
            result = save_event("e1", output_dir="saved")
        assert result["title"] == "Standup"
        assert result["filepath"].endswith(".md")

    def test_save_event_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = save_event("e1")
        assert "error" in result

    def test_save_event_unknown_provider(self):
        ws = _make_workspace(events=[{"id": "e1", "title": "Standup"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = save_event("e1", provider="nonexistent")
        assert "error" in result


class TestCreateEvent:
    def test_create_event_success(self):
        ws = _make_workspace(events=[])
        ws.calendar_providers[0].provider.create_event.return_value = {
            "id": "evt-new",
            "title": "Standup",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = create_event(
                "Standup",
                "2026-04-01T09:00:00",
                "2026-04-01T09:30:00",
                attendees=["a@b.com"],
            )
        assert result == {"id": "evt-new", "title": "Standup"}
        ws.calendar_providers[0].provider.create_event.assert_called_once_with(
            title="Standup",
            start="2026-04-01T09:00:00",
            end="2026-04-01T09:30:00",
            all_day=False,
            description=None,
            location=None,
            attendees=["a@b.com"],
        )

    def test_create_event_no_calendar_slots(self):
        ws = Workspace(name="test")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = create_event("X", "2026-04-01", "2026-04-02")
        assert "error" in result


class TestUpdateEvent:
    def test_update_event_success(self):
        ws = _make_workspace(events=[{"id": "e1"}])
        ws.calendar_providers[0].provider.update_event.return_value = {
            "id": "e1",
            "title": "New",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = update_event("e1", {"title": "New"})
        assert result["title"] == "New"
        ws.calendar_providers[0].provider.update_event.assert_called_once_with(
            "e1", {"title": "New"}
        )

    def test_update_event_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = update_event("e1", {"title": "X"})
        assert "error" in result


class TestDeleteEvent:
    def test_delete_event_success(self):
        ws = _make_workspace(events=[{"id": "e1"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = delete_event("e1")
        assert result == {"event_id": "e1", "status": "deleted"}
        ws.calendar_providers[0].provider.delete_event.assert_called_once_with("e1")

    def test_delete_event_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = delete_event("e1")
        assert "error" in result


class TestRsvpEvent:
    def test_rsvp_event_success(self):
        ws = _make_workspace(events=[{"id": "e1"}])
        ws.calendar_providers[0].provider.rsvp.return_value = {
            "id": "e1",
            "response": "accepted",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = rsvp_event("e1", "accepted")
        assert result["response"] == "accepted"
        ws.calendar_providers[0].provider.rsvp.assert_called_once_with("e1", "accepted")

    def test_rsvp_event_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = rsvp_event("e1", "accepted")
        assert "error" in result


# ---------------------------------------------------------------------------
# Workspace: file writes
# ---------------------------------------------------------------------------


class TestSaveFile:
    def test_save_file_success(self, tmp_path):
        ws = _make_workspace(files=[{"id": "f1", "title": "report"}])
        with (
            patch(f"{MODULE}._get_workspace", return_value=ws),
            patch(
                "iobox.processing.markdown.convert_file_to_markdown",
                return_value="# File",
            ),
        ):
            result = save_file("f1", output_dir="saved")
        assert result["filepath"].endswith(".md")
        assert "name" in result

    def test_save_file_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = save_file("f1")
        assert "error" in result


class TestDownloadFile:
    def test_download_file_success(self, mcp_root):
        ws = _make_workspace(files=[{"id": "f1"}])
        ws.file_providers[0].provider.download_file.return_value = b"hello world"
        target = mcp_root / "out" / "file.bin"
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = download_file("f1", str(target))
        assert result["bytes_written"] == len(b"hello world")
        assert result["filepath"] == str(target)
        assert target.read_bytes() == b"hello world"

    def test_download_file_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = download_file("f1", "/tmp/x")
        assert "error" in result


class TestUploadFile:
    def test_upload_file_success(self, mcp_root):
        local = mcp_root / "report.pdf"
        local.write_bytes(b"data")
        ws = _make_workspace(files=[{"id": "f1"}])
        ws.file_providers[0].provider.upload_file.return_value = {
            "id": "uploaded-1",
            "title": "report.pdf",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = upload_file(str(local))
        assert result == {"id": "uploaded-1", "name": "report.pdf"}

    def test_upload_file_missing_local(self, tmp_path):
        result = upload_file(str(tmp_path / "missing.pdf"))
        assert "error" in result


class TestDeleteFile:
    def test_delete_file_trash(self):
        ws = _make_workspace(files=[{"id": "f1"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = delete_file("f1")
        assert result == {"file_id": "f1", "status": "trashed"}
        ws.file_providers[0].provider.delete_file.assert_called_once_with("f1", permanent=False)

    def test_delete_file_permanent(self):
        ws = _make_workspace(files=[{"id": "f1"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = delete_file("f1", permanent=True)
        assert result == {"file_id": "f1", "status": "deleted_permanently"}
        ws.file_providers[0].provider.delete_file.assert_called_once_with("f1", permanent=True)


class TestCreateFolder:
    def test_create_folder_success(self):
        ws = _make_workspace(files=[{"id": "f1"}])
        ws.file_providers[0].provider.create_folder.return_value = {
            "id": "folder-1",
            "title": "New Folder",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = create_folder("New Folder")
        assert result == {"id": "folder-1", "name": "New Folder"}
        ws.file_providers[0].provider.create_folder.assert_called_once_with(
            "New Folder", parent_id=None
        )

    def test_create_folder_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = create_folder("X")
        assert "error" in result


# ---------------------------------------------------------------------------
# Workspace: discovery + auth
# ---------------------------------------------------------------------------


class TestListWorkspaces:
    def test_list_workspaces(self):
        with (
            patch(
                "iobox.space_config.list_spaces",
                return_value=["personal", "work"],
            ),
            patch("iobox.space_config.get_active_space", return_value="personal"),
        ):
            result = list_workspaces()
        assert result == {"workspaces": ["personal", "work"], "active": "personal"}


class TestSetActiveWorkspace:
    def test_set_active_workspace_success(self):
        with (
            patch("iobox.space_config.list_spaces", return_value=["personal", "work"]),
            patch("iobox.space_config.set_active_space") as mock_set,
        ):
            result = set_active_workspace("work")
        assert result == {"active": "work"}
        mock_set.assert_called_once_with("work")

    def test_set_active_workspace_unknown(self):
        with (
            patch("iobox.space_config.list_spaces", return_value=["personal"]),
            patch("iobox.space_config.set_active_space") as mock_set,
        ):
            result = set_active_workspace("nope")
        assert "error" in result
        mock_set.assert_not_called()


def _make_full_workspace():
    """Build a workspace with one slot of each type (mock providers)."""

    def provider(class_name):
        return type(class_name, (MagicMock,), {})()

    ws = Workspace(
        name="personal",
        email_providers=[
            ProviderSlot("personal-gmail", provider("GmailProvider"), mode="dangerous")
        ],
        calendar_providers=[
            ProviderSlot("personal-cal", provider("GoogleCalendarProvider"), mode="readonly")
        ],
        file_providers=[ProviderSlot("personal-drive", provider("GoogleDriveProvider"))],
    )
    ws.search_emails = MagicMock(return_value=[])
    return ws


class TestListProviderSlots:
    def test_list_provider_slots(self):
        ws = _make_full_workspace()
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = list_provider_slots()
        assert result["workspace"] == "personal"
        assert len(result["email"]) == 1
        assert result["email"][0] == {
            "name": "personal-gmail",
            "mode": "dangerous",
            "provider_class": "GmailProvider",
        }
        assert result["calendar"][0]["mode"] == "readonly"
        assert result["file"][0]["name"] == "personal-drive"

    def test_list_provider_slots_no_workspace(self):
        with patch(f"{MODULE}.load_workspace", side_effect=NoWorkspaceError("No active workspace")):
            result = list_provider_slots()
        assert "error" in result


# ---------------------------------------------------------------------------
# Email tools: workspace routing
# ---------------------------------------------------------------------------


class TestEmailToolsWorkspaceRouting:
    def test_search_gmail_routes_via_workspace(self):
        """search_emails with workspace fans out via Workspace.search_emails."""
        ws = _make_full_workspace()
        ws.search_emails.return_value = [{"message_id": "m1", "from_": "x@y.com"}]
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = search_emails("hello", workspace="personal")
        assert len(result) == 1
        assert result[0]["from"] == "x@y.com"
        ws.search_emails.assert_called_once()

    def test_search_gmail_with_provider_filter(self):
        ws = _make_full_workspace()
        ws.search_emails.return_value = []
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            search_emails("hello", provider="personal-gmail")
        _, kwargs = ws.search_emails.call_args
        assert kwargs["providers"] == ["personal-gmail"]

    def test_send_email_routes_to_named_slot(self):
        """send_email with provider= picks the named slot via _resolve_email_provider."""
        ws = _make_full_workspace()
        ws.email_providers[0].provider.send_message.return_value = {
            "message_id": "sent-1",
            "id": "sent-1",
        }
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = send_email("bob@example.com", "Hi", "Body", provider="personal-gmail")
        assert result["id"] == "sent-1"
        ws.email_providers[0].provider.send_message.assert_called_once()

    def test_send_email_unknown_provider_returns_error(self):
        ws = _make_full_workspace()
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = send_email("bob@example.com", "Hi", "Body", provider="nonexistent")
        assert "nonexistent" in result["error"]
        ws.email_providers[0].provider.send_message.assert_not_called()

    def test_single_email_slot_is_used_without_provider(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1", "from_": "x"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            assert send_email("bob@example.com", "Hi", "Body")["id"] == "sent-1"
            result = search_emails("hello")
        assert [(r["message_id"], r["from"], r["slot"]) for r in result] == [
            ("m1", "x", "personal")
        ]

    def test_several_email_slots_need_provider_for_single_item_tools(self):
        a, b = _make_provider(), _make_provider()
        ws = Workspace(
            name="t",
            email_providers=[
                ProviderSlot("a", a, mode="dangerous"),
                ProviderSlot("b", b, mode="dangerous"),
            ],
        )
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = send_email("bob@example.com", "Hi", "Body")
        assert "several email accounts (a, b)" in result["error"]
        a.send_message.assert_not_called()
        b.send_message.assert_not_called()

    def test_slot_mode_limits_tools(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="standard")):
            sent = send_email("bob@example.com", "Hi", "Body")
            labelled = modify_labels("m1", star=True)
        assert "'personal' is a standard account" in sent["error"]
        assert "iobox space mode" in sent["error"]
        provider.send_message.assert_not_called()
        assert labelled["status"] == "modified"


# ---------------------------------------------------------------------------
# Workspace loading: no silent fallback (SEC-05, MCP-05)
# ---------------------------------------------------------------------------


class TestWorkspaceLoading:
    def test_no_workspace_is_an_error_for_every_kind_of_tool(self):
        for result in (
            send_email("bob@example.com", "Hi", "Body"),
            search_emails("hello")[0],
            list_events()[0],
            get_file("f1"),
            search_workspace("x")[0],
        ):
            assert "iobox space create" in result["error"]

    def test_misspelled_workspace_is_an_error(self):
        _save_space("personal", [_entry("me@gmail.com")], active=True)
        result = send_email("bob@example.com", "Hi", "Body", workspace="typo")
        assert "Workspace 'typo' not found" in result["error"]
        assert "personal" in result["error"]

    def test_unloadable_active_workspace_is_an_error(self):
        with (
            patch("iobox.space_config.get_active_space", return_value="work"),
            patch("iobox.space_config.load_space", side_effect=ValueError("bad toml")),
        ):
            result = list_events()
        assert len(result) == 1 and "work" in result[0]["error"]

    def test_workspace_without_email_slots_errors(self):
        ws = _make_full_workspace()
        ws.email_providers = []
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            sent = send_email("bob@example.com", "Hi", "Body")
            found = search_emails("hello")
        assert "no email accounts" in sent["error"]
        assert "no email accounts" in found[0]["error"]

    def test_get_workspace_loads_named_space_from_disk(self):
        from iobox.mcp_server._core import _get_workspace

        _save_space("personal", [_entry("me@gmail.com")])
        ws = _get_workspace("personal")
        assert [s.name for s in ws.email_providers] == ["me-gmail"]


# ---------------------------------------------------------------------------
# Filesystem confinement (SEC-01, SEC-03, SEC-04)
# ---------------------------------------------------------------------------


class TestConfinePath:
    def test_relative_resolves_under_root(self, mcp_root):
        from iobox.mcp_server._paths import _confine_path

        assert _confine_path("a/b.txt") == mcp_root / "a" / "b.txt"
        assert _confine_path(None) == mcp_root
        assert _confine_path(".") == mcp_root

    def test_absolute_inside_root_allowed(self, mcp_root):
        from iobox.mcp_server._paths import _confine_path

        assert _confine_path(str(mcp_root / "x.bin")) == mcp_root / "x.bin"

    def test_traversal_rejected(self):
        from iobox.mcp_server._paths import PathNotAllowedError, _confine_path

        with pytest.raises(PathNotAllowedError):
            _confine_path("../escape.txt")
        with pytest.raises(PathNotAllowedError):
            _confine_path("sub/../../escape.txt")

    def test_absolute_outside_rejected(self, tmp_path):
        from iobox.mcp_server._paths import PathNotAllowedError, _confine_path

        with pytest.raises(PathNotAllowedError):
            _confine_path(str(tmp_path / "elsewhere.txt"))
        with pytest.raises(PathNotAllowedError):
            _confine_path("/etc/passwd")

    def test_symlink_escape_rejected(self, mcp_root, tmp_path):
        from iobox.mcp_server._paths import PathNotAllowedError, _confine_path

        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("s")
        (mcp_root / "linkdir").symlink_to(outside)
        (mcp_root / "linkfile").symlink_to(outside / "secret.txt")
        with pytest.raises(PathNotAllowedError):
            _confine_path("linkdir/secret.txt")
        with pytest.raises(PathNotAllowedError):
            _confine_path("linkfile")
        with pytest.raises(PathNotAllowedError):
            _confine_path("linkdir/new.bin")

    def test_iobox_home_denied_even_when_root_contains_it(self, tmp_path, monkeypatch):
        from iobox.mcp_server._paths import PathNotAllowedError, _confine_path

        home = tmp_path / "home"
        (home / ".iobox" / "tokens" / "me").mkdir(parents=True)
        (home / ".iobox" / "tokens" / "me" / "token_standard.json").write_text("{}")
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("IOBOX_MCP_ROOT", str(home))
        monkeypatch.setattr("iobox.space_config.IOBOX_HOME", home / ".iobox")
        with pytest.raises(PathNotAllowedError):
            _confine_path("~/.iobox/tokens/me/token_standard.json")
        with pytest.raises(PathNotAllowedError):
            _confine_path(".iobox/tokens/me/token_standard.json")
        with pytest.raises(PathNotAllowedError):
            _confine_path(".iobox")
        assert _confine_path("notes/a.md") == Path(os.path.realpath(home)) / "notes" / "a.md"

    def test_relocated_home_and_client_secrets_denied(self, mcp_root, monkeypatch):
        from iobox.mcp_server._paths import PathNotAllowedError, _confine_path

        monkeypatch.setattr("iobox.space_config.IOBOX_HOME", mcp_root / "state")
        monkeypatch.setenv("IOBOX_GOOGLE_CLIENT_SECRETS", str(mcp_root / "client.json"))
        for name in ("state/tokens/a/token_standard.json", "state", "client.json"):
            with pytest.raises(PathNotAllowedError):
                _confine_path(name)
        assert _confine_path("credentials.json") == mcp_root / "credentials.json"

    def test_root_created_on_demand(self, tmp_path, monkeypatch):
        from iobox.mcp_server._paths import _mcp_root

        target = tmp_path / "fresh" / "root"
        monkeypatch.setenv("IOBOX_MCP_ROOT", str(target))
        assert _mcp_root() == Path(os.path.realpath(target))
        assert target.is_dir()

    def test_default_root_is_home_iobox(self, tmp_path, monkeypatch):
        from iobox.mcp_server._paths import _mcp_root

        monkeypatch.delenv("IOBOX_MCP_ROOT", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path))
        assert _mcp_root() == Path(os.path.realpath(tmp_path)) / "iobox"


class TestDownloadConfinement:
    def test_attachment_outside_root_refused(self, tmp_path):
        from iobox.mcp_server import download_email_attachment

        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = download_email_attachment("m1", "a1", output_path=str(tmp_path / "x.bin"))
        assert "error" in result
        provider.download_attachment.assert_not_called()

    def test_attachment_written_inside_root(self, mcp_root):
        from iobox.mcp_server import download_email_attachment

        provider = _make_provider()
        provider.download_attachment.return_value = b"data"
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = download_email_attachment("m1", "a1", output_path="att/x.bin")
        assert result == {"filepath": str(mcp_root / "att" / "x.bin"), "bytes_written": 4}
        assert (mcp_root / "att" / "x.bin").read_bytes() == b"data"

    def test_attachment_does_not_overwrite(self, mcp_root):
        from iobox.mcp_server import download_email_attachment

        existing = mcp_root / "keep.txt"
        existing.write_bytes(b"original")
        provider = _make_provider()
        provider.download_attachment.return_value = b"new"
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = download_email_attachment("m1", "a1", output_path="keep.txt")
        assert "error" in result
        assert existing.read_bytes() == b"original"

    def test_attachment_base64_needs_no_path(self):
        from iobox.mcp_server import download_email_attachment

        provider = _make_provider()
        provider.download_attachment.return_value = b"hi"
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = download_email_attachment("m1", "a1", return_base64=True)
        assert result["data"] == "aGk="

    def test_download_file_outside_root_refused(self, tmp_path):
        ws = _make_workspace(files=[{"id": "f1"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = download_file("f1", str(tmp_path / "evil.bin"))
        assert "error" in result
        ws.file_providers[0].provider.download_file.assert_not_called()

    def test_download_file_does_not_overwrite(self, mcp_root):
        (mcp_root / "f.bin").write_bytes(b"original")
        ws = _make_workspace(files=[{"id": "f1"}])
        ws.file_providers[0].provider.download_file.return_value = b"new"
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = download_file("f1", "f.bin")
        assert "error" in result
        assert (mcp_root / "f.bin").read_bytes() == b"original"

    def test_save_email_output_dir_outside_root_refused(self, tmp_path):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = save_email("m1", output_dir=str(tmp_path / "elsewhere"))
        assert "error" in result
        assert not (tmp_path / "elsewhere").exists()

    def test_save_thread_id_traversal_refused(self, mcp_root):
        provider = _make_provider()
        provider.get_thread.return_value = [{"subject": "S", "message_id": "m1", "from_": "x"}]
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{EMAIL}.convert_thread_to_markdown", return_value="# T"),
        ):
            result = save_thread("x/../../../escape", output_dir="out")
        assert isinstance(result, dict) and "error" in result


class TestOutgoingFileConfinement:
    def test_draft_attachment_outside_root_refused(self, tmp_path):
        secret = tmp_path / "secret.txt"
        secret.write_text("s")
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_draft("a@b.com", "S", "B", attachments=[str(secret)])
        assert "error" in result
        provider.create_draft.assert_not_called()

    def test_send_attachment_token_file_refused(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        token = home / ".iobox" / "tokens" / "me" / "token_standard.json"
        token.parent.mkdir(parents=True)
        token.write_text("{}")
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("IOBOX_MCP_ROOT", str(home))
        monkeypatch.setattr("iobox.space_config.IOBOX_HOME", home / ".iobox")
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = send_email("a@b.com", "S", "B", attachments=[str(token)])
        assert "error" in result
        provider.send_message.assert_not_called()

    def test_missing_attachment_refused(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_draft("a@b.com", "S", "B", attachments=["nope.pdf"])
        assert "error" in result

    def test_upload_outside_root_refused(self, tmp_path):
        local = tmp_path / "report.pdf"
        local.write_bytes(b"data")
        ws = _make_workspace(files=[{"id": "f1"}])
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = upload_file(str(local))
        assert "error" in result
        ws.file_providers[0].provider.upload_file.assert_not_called()

    def test_upload_inside_root_passes_resolved_path(self, mcp_root):
        (mcp_root / "r.pdf").write_bytes(b"data")
        ws = _make_workspace(files=[{"id": "f1"}])
        ws.file_providers[0].provider.upload_file.return_value = {"id": "u1", "title": "r.pdf"}
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            upload_file("r.pdf")
        ws.file_providers[0].provider.upload_file.assert_called_once_with(
            str(mcp_root / "r.pdf"), parent_id=None, name="r.pdf"
        )


# ---------------------------------------------------------------------------
# Mode allowlists (SEC-02)
# ---------------------------------------------------------------------------


class TestModeAllowlists:
    def test_send_gmail_draft_is_dangerous_only(self):
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        assert "send_draft" not in MCP_TOOLS_BY_MODE[AccessMode.readonly]
        assert "send_draft" not in MCP_TOOLS_BY_MODE[AccessMode.standard]
        assert "send_draft" in MCP_TOOLS_BY_MODE[AccessMode.dangerous]

    def test_standard_has_no_outbound_mail_tool(self):
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        outbound = {"send_email", "send_draft", "forward_email", "batch_forward_emails"}
        assert not outbound & MCP_TOOLS_BY_MODE[AccessMode.standard]

    def test_auth_status_standard_reports_no_send(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "standard")
        _save_space("personal", [_entry("me@gmail.com")], active=True)
        result = auth_status()
        assert result["available_write_ops"] is True
        assert result["available_send_ops"] is False
        assert "dangerous" in result["mode_hint"]

    def test_capabilities_match_registered_tools(self, monkeypatch):
        from iobox.mcp_server._workspace_tools import (
            _SEND_OP_TOOLS,
            _WRITE_OP_TOOLS,
            _mode_capabilities,
        )
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        for mode in AccessMode:
            monkeypatch.setenv("IOBOX_MODE", mode.value)
            caps = _mode_capabilities()
            allowed = MCP_TOOLS_BY_MODE[mode]
            assert caps["available_send_ops"] == any(t in allowed for t in _SEND_OP_TOOLS)
            assert caps["available_write_ops"] == any(t in allowed for t in _WRITE_OP_TOOLS)


# ---------------------------------------------------------------------------
# Batch guard rails and partial failure (SEC-06, MCP-01)
# ---------------------------------------------------------------------------


def _batch_calls():
    """(tool, kwargs) for each destructive batch tool."""
    return [
        (batch_trash_emails, {}),
        (batch_forward_emails, {"to": "bob@example.com"}),
        (batch_modify_labels, {"archive": True}),
    ]


class TestBatchGuardRails:
    @pytest.mark.parametrize("query", ["", "   "])
    def test_empty_query_refused(self, query):
        for tool, extra in _batch_calls():
            provider = _make_provider()
            with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
                result = tool(query, **extra)
            assert "error" in result, tool.__name__
            provider.search_emails.assert_not_called()

    @pytest.mark.parametrize("days", [0, -3])
    def test_days_below_one_refused(self, days):
        for tool, extra in _batch_calls():
            provider = _make_provider()
            with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
                result = tool("from:x@y.com", days=days, **extra)
            assert "error" in result, tool.__name__
            provider.search_emails.assert_not_called()

    def test_forward_explicit_start_date_allows_days_zero(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails(
                "subject:x", "bob@example.com", days=0, start_date="2024/01/01"
            )
        assert result["forwarded_count"] == 1

    def test_invalid_date_refused(self):
        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails("subject:x", "bob@example.com", start_date="soon")
        assert "error" in result

    def test_max_results_clamped(self):
        for tool, extra in _batch_calls():
            provider = _make_provider()
            provider.search_emails.return_value = [{"message_id": f"m{i}"} for i in range(150)]
            with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
                result = tool("from:x@y.com", max_results=100000, **extra)
            query = provider.search_emails.call_args[0][0]
            assert query.max_results == 100, tool.__name__
            assert result["matched_count"] == 100
            assert "clamped" in result["detail"]

    def test_days_bounds_query(self):
        from datetime import date, timedelta

        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            batch_trash_emails("from:x@y.com", days=3)
        query = provider.search_emails.call_args[0][0]
        assert query.after == date.today() - timedelta(days=3)


class TestBatchPartialFailure:
    def test_trash_continues_after_failure(self):
        provider = _make_provider()
        provider.search_emails.return_value = [
            {"message_id": "m1"},
            {"message_id": "m2"},
            {"message_id": "m3"},
        ]
        provider.trash.side_effect = [None, RuntimeError("rate limited"), None]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_trash_emails("from:x@y.com")
        assert result["trashed_count"] == 2
        assert result["matched_count"] == 3
        assert result["succeeded"] == ["m1", "m3"]
        assert result["failed"] == [
            {"message_id": "m2", "slot": "personal", "error": "rate limited"}
        ]

    def test_forward_continues_after_failure(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        provider.forward_message.side_effect = [RuntimeError("boom"), {"message_id": "f2"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_forward_emails("from:x@y.com", "bob@example.com")
        assert result["forwarded_count"] == 1
        assert result["succeeded"] == ["m2"]
        assert result["failed"][0]["message_id"] == "m1"

    def test_modify_continues_after_failure(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        provider.archive.side_effect = [None, RuntimeError("gone")]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = batch_modify_labels("from:x@y.com", archive=True)
        assert result["modified_count"] == 1
        assert result["succeeded"] == ["m1"]
        assert result["failed"] == [{"message_id": "m2", "slot": "personal", "error": "gone"}]

    def test_save_by_query_reports_failed(self):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}, {"message_id": "m2"}]
        provider.batch_get_emails.return_value = [
            {"message_id": "m1", "subject": "A", "from_": "x"},
            {"message_id": "m2", "error": "Not found"},
        ]
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{BATCH}.check_for_duplicates", return_value=[]),
            patch(f"{BATCH}.convert_email_to_markdown", return_value="# Email"),
            patch(f"{BATCH}.save_email_to_markdown", return_value="email.md"),
        ):
            result = save_emails_by_query("in:inbox")
        assert result["saved_count"] == 1
        assert result["failed"] == [{"message_id": "m2", "slot": "personal", "error": "Not found"}]


# ---------------------------------------------------------------------------
# No interactive OAuth from the server (MCP-02)
# ---------------------------------------------------------------------------


class TestNoInteractiveAuth:
    def test_auth_status_live_matches_deduplicated_slot_names(self):
        """Legacy configs with duplicate slugs get renamed slots (x, x-2)."""
        from iobox.workspace import Workspace

        first = _entry("tim@gmail.com", scopes=("email",))
        second = _entry("tim@gmail.co.uk", scopes=("email",), number=2)
        second.slug = first.slug  # as written by an older iobox
        _give_token(first)
        _save_space("personal", [first, second])

        from iobox.space_config import load_space

        with patch("iobox.providers.google.email.GmailProvider.get_profile") as profile:
            profile.return_value = {"emailAddress": "tim@gmail.com"}
            ws = Workspace.from_config(load_space("personal"))
            with patch(f"{MODULE}._get_workspace", return_value=ws):
                result = auth_status(live=True)

        assert [s.name for s in ws.email_providers] == ["tim-gmail", "tim-gmail-2"]
        assert result["slots"]["tim-gmail"]["authenticated"] is True
        assert result["slots"]["tim-gmail-2"]["authenticated"] is False
        assert profile.call_count == 1

    def test_auth_status_live_skips_slots_without_token(self):
        authed = _entry("me@gmail.com", scopes=("email", "drive"))
        missing = _entry("other@gmail.com", scopes=("email",), number=2)
        _give_token(authed)
        _save_space("personal", [authed, missing])

        ws = MagicMock()
        ws.name = "personal"
        slots = {}
        for name, entry in (
            (authed.slug, authed),
            (f"{authed.slug}-drive", authed),
            (missing.slug, missing),
        ):
            s = MagicMock()
            s.name = name
            s.service_id = entry.id
            s.provider.get_profile.return_value = {"emailAddress": "x@y.com"}
            slots[name] = s
        ws.email_providers = [slots[authed.slug], slots[missing.slug]]
        ws.calendar_providers = []
        ws.file_providers = [slots[f"{authed.slug}-drive"]]

        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = auth_status(live=True)

        assert result["slots"][authed.slug]["authenticated"] is True
        assert result["slots"][f"{authed.slug}-drive"]["authenticated"] is True
        assert result["slots"][missing.slug]["authenticated"] is False
        assert "iobox space login" in result["slots"][missing.slug]["error"]
        slots[missing.slug].provider.get_profile.assert_not_called()

    def test_sync_records_state_for_the_query(self, mcp_root):
        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m1"}]
        provider.batch_get_emails.return_value = [{"message_id": "m1", "from_": "x"}]
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{BATCH}.check_for_duplicates", return_value=[]),
            patch(f"{BATCH}.convert_email_to_markdown", return_value="# E"),
            patch(f"{BATCH}.save_email_to_markdown", return_value="e.md"),
        ):
            result = save_emails_by_query("in:inbox", output_dir="sync", sync=True)
        assert result["saved_count"] == 1

        from iobox.processing.file_manager import SyncState

        state = SyncState(str(mcp_root / "sync"))
        assert state.load()
        assert state.query == "in:inbox"
        assert state.synced_message_ids == ["m1"]
        assert state.last_sync_time is not None

    def test_incremental_sync_reuses_query_window_and_skips_synced(self, mcp_root):
        from datetime import date

        from iobox.processing.file_manager import SyncState

        out = mcp_root / "sync"
        out.mkdir()
        seeded = SyncState(str(out))
        seeded.query = "in:inbox"
        seeded.last_sync_time = "2026-10-20T08:00:00+00:00"
        seeded.synced_message_ids = ["m-old"]
        seeded.save()

        provider = _make_provider()
        provider.search_emails.return_value = [{"message_id": "m-old"}, {"message_id": "m-new"}]
        provider.batch_get_emails.return_value = [{"message_id": "m-new", "from_": "x"}]
        with (
            patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)),
            patch(f"{BATCH}.check_for_duplicates", return_value=[]),
            patch(f"{EMAIL}.convert_email_to_markdown", return_value="# E"),
            patch(f"{EMAIL}.save_email_to_markdown", return_value="e.md"),
        ):
            result = save_emails_by_query("in:inbox", output_dir="sync", sync=True)

        assert result["saved_count"] == 1
        assert result["skipped_count"] == 1
        query = provider.search_emails.call_args.args[0]
        assert query.text == "in:inbox"
        assert query.after == date(2026, 10, 19)
        assert provider.batch_get_emails.call_args.args[0] == ["m-new"]
        provider.get_new_messages.assert_not_called()


# ---------------------------------------------------------------------------
# get_emails alignment (MCP-03)
# ---------------------------------------------------------------------------


class TestGetEmailsAlignment:
    def test_dropped_id_reported_in_place(self):
        """Outlook-style: provider silently omits a missing ID."""
        provider = _make_provider()
        provider.batch_get_emails.return_value = [
            {"message_id": "m1", "from_": "a", "subject": "A"},
            {"message_id": "m3", "from_": "c", "subject": "C"},
        ]
        provider.get_email_content.side_effect = KeyError("m2 not found")
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m2", "m3"])
        assert [r["message_id"] for r in result] == ["m1", "m2", "m3"]
        assert "error" in result[1]
        assert "error" not in result[0] and "error" not in result[2]

    def test_reordered_response_returned_in_input_order(self):
        provider = _make_provider()
        provider.batch_get_emails.return_value = [
            {"message_id": "m2", "from_": "b"},
            {"message_id": "m1", "from_": "a"},
        ]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m2"])
        assert [r["from"] for r in result] == ["a", "b"]

    def test_dropped_id_recovered_by_single_fetch(self):
        provider = _make_provider()
        provider.batch_get_emails.return_value = [{"message_id": "m1", "from_": "a"}]
        provider.get_email_content.return_value = {"message_id": "m2", "from_": "b"}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m2"])
        assert result[1] == {"message_id": "m2", "from": "b"}

    def test_batch_exception_falls_back_per_message(self):
        provider = _make_provider()
        provider.batch_get_emails.side_effect = RuntimeError("batch endpoint down")

        def _one(mid, _ct):
            if mid == "bad":
                raise RuntimeError("nope")
            return {"message_id": mid, "from_": "x"}

        provider.get_email_content.side_effect = _one
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "bad", "m2"])
        assert [r["message_id"] for r in result] == ["m1", "bad", "m2"]
        assert result[1] == {"message_id": "bad", "error": "nope"}
        assert "error" not in result[0] and "error" not in result[2]

    def test_duplicate_ids_each_get_an_entry(self):
        provider = _make_provider()
        provider.batch_get_emails.return_value = [{"message_id": "m1", "from_": "a"}]
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = get_emails(["m1", "m1"])
        assert len(result) == 2


# ---------------------------------------------------------------------------
# No accepted-but-ignored parameters (MCP-04)
# ---------------------------------------------------------------------------


class TestToolParameters:
    def test_every_tool_parameter_is_used(self):
        import ast
        import inspect
        import textwrap

        from iobox.mcp_server import _ALL_TOOLS

        unused = []
        for name, wrapper in _ALL_TOOLS.items():
            fn = inspect.unwrap(wrapper)
            tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
            func = tree.body[0]
            assert isinstance(func, ast.FunctionDef)
            used = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)}
            unused += [f"{name}.{a.arg}" for a in func.args.args if a.arg not in used]
        assert unused == []

    def test_save_tools_drop_ignored_params(self):
        import inspect

        assert "include_spam_trash" not in inspect.signature(save_email).parameters
        params = inspect.signature(save_thread).parameters
        assert "include_spam_trash" not in params
        assert "prefer_html" not in params


# ---------------------------------------------------------------------------
# semantic_search_workspace with no index (MCP-06)
# ---------------------------------------------------------------------------


class TestSemanticSearchWorkspace:
    def test_missing_index_returns_clear_error_without_side_effects(self):
        import iobox.space_config as sc
        from iobox.mcp_server import semantic_search_workspace

        _save_space("personal", [_entry("me@gmail.com")], active=True)
        with (
            patch("iobox.processing.embed.get_backend") as get_backend,
            patch("iobox.processing.embed.semantic_search") as search,
        ):
            result = semantic_search_workspace("budget")
        assert len(result) == 1
        assert "No semantic index for workspace personal" in result[0]["error"]
        get_backend.assert_not_called()
        search.assert_not_called()
        assert not (sc.INDEXES_DIR / "personal").exists()

    def test_empty_index_returns_error(self):
        import sqlite3

        import iobox.space_config as sc
        from iobox.mcp_server import semantic_search_workspace

        _save_space("personal", [_entry("me@gmail.com")])
        db = sc.INDEXES_DIR / "personal" / "index.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE resource_embeddings (resource_id TEXT, workspace TEXT, "
            "resource_type TEXT, provider_id TEXT, content_hash TEXT, embedding_json TEXT)"
        )
        conn.commit()
        conn.close()
        with patch("iobox.processing.embed.semantic_search") as search:
            result = semantic_search_workspace("budget", workspace="personal")
        assert "No semantic index" in result[0]["error"]
        search.assert_not_called()

    def test_populated_index_searches(self):
        import sqlite3

        import iobox.space_config as sc
        from iobox.mcp_server import semantic_search_workspace

        _save_space("personal", [_entry("me@gmail.com")])
        db = sc.INDEXES_DIR / "personal" / "index.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE resource_embeddings (resource_id TEXT, workspace TEXT, "
            "resource_type TEXT, provider_id TEXT, content_hash TEXT, embedding_json TEXT)"
        )
        conn.execute(
            "INSERT INTO resource_embeddings VALUES ('r1', 'personal', 'email', 'p', 'h', '[]')"
        )
        conn.commit()
        conn.close()
        hits = [{"id": "r1", "resource_type": "email", "provider_id": "p", "score": 0.9}]
        with (
            patch("iobox.processing.embed.get_backend", return_value="backend"),
            patch("iobox.processing.embed.semantic_search", return_value=hits) as search,
        ):
            result = semantic_search_workspace("budget", workspace="personal")
        assert result == hits
        _, kwargs = search.call_args
        assert kwargs["credentials_dir"] == str(sc.IOBOX_HOME)

    def test_unknown_workspace_returns_error(self):
        from iobox.mcp_server import semantic_search_workspace

        result = semantic_search_workspace("budget", workspace="../../etc")
        assert "not found" in result[0]["error"]


# ---------------------------------------------------------------------------
# Fan-out results: slot tags, slot errors, unknown slots (WS-01, WS-02)
# ---------------------------------------------------------------------------


class TestFanOutSlotReporting:
    def _workspace(self):
        from iobox.workspace import ProviderSlot, Workspace

        ok = MagicMock()
        ok.list_events.return_value = [
            {"id": "e1", "title": "Standup", "start": "2026-11-02T09:00:00+00:00"}
        ]
        broken = MagicMock()
        broken.list_events.side_effect = RuntimeError("token revoked")
        return Workspace(
            name="personal",
            calendar_providers=[
                ProviderSlot(name="me-gmail-cal", provider=ok),
                ProviderSlot(name="work-gmail-cal", provider=broken),
            ],
        )

    def test_results_carry_slot_and_failed_slots_are_reported(self):
        from iobox.mcp_server import list_events

        with patch(f"{MODULE}._get_workspace", return_value=self._workspace()):
            result = list_events(after="2026-11-01")

        events = [r for r in result if "id" in r]
        errors = [r for r in result if "error" in r]
        assert [e["slot"] for e in events] == ["me-gmail-cal"]
        assert errors == [
            {"slot": "work-gmail-cal", "error": "Slot 'work-gmail-cal' failed: token revoked"}
        ]

    def test_unknown_provider_slot_is_an_error_not_empty(self):
        from iobox.mcp_server import list_events

        with patch(f"{MODULE}._get_workspace", return_value=self._workspace()):
            result = list_events(provider="wrok-gmail-cal")

        assert len(result) == 1
        assert "No calendar account 'wrok-gmail-cal'" in result[0]["error"]
        assert "me-gmail-cal" in result[0]["error"]


# ---------------------------------------------------------------------------
# Tool surface and batch routing across accounts
# ---------------------------------------------------------------------------


class TestToolSurface:
    def test_every_tool_is_in_a_mode_table_and_vice_versa(self):
        from iobox.mcp_server import _ALL_TOOLS
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        assert set(_ALL_TOOLS) == MCP_TOOLS_BY_MODE[AccessMode.dangerous]

    def test_no_gmail_specific_tool_names(self):
        from iobox.mcp_server import _ALL_TOOLS

        assert not [name for name in _ALL_TOOLS if "gmail" in name]

    def test_tier_changes(self):
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        assert "delete_file" not in MCP_TOOLS_BY_MODE[AccessMode.standard]
        assert "delete_file" in MCP_TOOLS_BY_MODE[AccessMode.dangerous]
        assert "untrash_email" in MCP_TOOLS_BY_MODE[AccessMode.standard]
        assert "untrash_email" not in MCP_TOOLS_BY_MODE[AccessMode.readonly]


class TestBatchAcrossAccounts:
    def _ws(self, mode_b="dangerous"):
        a, b = _make_provider(), _make_provider()
        a.search_emails.return_value = [{"message_id": "a1", "date": "2026-03-02"}]
        b.search_emails.return_value = [{"message_id": "b1", "date": "2026-03-01"}]
        ws = Workspace(
            name="t",
            email_providers=[
                ProviderSlot("a", a, mode="dangerous"),
                ProviderSlot("b", b, mode=mode_b),
            ],
        )
        return ws, a, b

    def test_batch_trash_acts_through_each_messages_slot(self):
        ws, a, b = self._ws()
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = batch_trash_emails("from:x")
        assert result["trashed_count"] == 2
        a.trash.assert_called_once_with("a1")
        b.trash.assert_called_once_with("b1")

    def test_batch_respects_each_slots_mode(self):
        ws, a, b = self._ws(mode_b="standard")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = batch_trash_emails("from:x")
        assert result["succeeded"] == ["a1"]
        assert result["failed"][0]["message_id"] == "b1"
        assert "standard account" in result["failed"][0]["error"]
        b.trash.assert_not_called()

    def test_batch_reports_failed_slot_search(self):
        ws, a, b = self._ws()
        b.search_emails.side_effect = RuntimeError("revoked")
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = batch_modify_labels("from:x", star=True)
        assert result["modified_count"] == 1
        assert result["slot_errors"] == {"b": "revoked"}

    def test_save_emails_by_query_fetches_from_each_slot(self):
        ws, a, b = self._ws()
        a.batch_get_emails.return_value = [{"message_id": "a1", "subject": "A", "from_": "x"}]
        b.batch_get_emails.return_value = [{"message_id": "b1", "subject": "B", "from_": "y"}]
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = save_emails_by_query("from:x")
        assert result["saved_count"] == 2
        a.batch_get_emails.assert_called_once_with(["a1"], preferred_content_type="text/html")
        b.batch_get_emails.assert_called_once_with(["b1"], preferred_content_type="text/html")

    def test_end_date_is_inclusive(self):
        ws, a, _ = self._ws()
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            search_emails("x", start_date="2026-01-01", end_date="2026-01-31", provider="a")
        q = a.search_emails.call_args[0][0]
        from datetime import date

        assert (q.after, q.before) == (date(2026, 1, 1), date(2026, 2, 1))

    def test_bad_date_is_an_error(self):
        ws, _, _ = self._ws()
        with patch(f"{MODULE}._get_workspace", return_value=ws):
            result = search_emails("x", start_date="last week")
        assert "Invalid date" in result[0]["error"]


# ---------------------------------------------------------------------------
# Gmail filters and label polling
# ---------------------------------------------------------------------------


class TestFilterTools:
    def test_tiers(self):
        from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode

        readonly = MCP_TOOLS_BY_MODE[AccessMode.readonly]
        standard = MCP_TOOLS_BY_MODE[AccessMode.standard]
        assert {"preview_filter", "list_filters", "poll_emails"} <= readonly
        assert {"create_filter", "delete_filter"} <= standard
        assert not {"create_filter", "delete_filter"} & readonly

    def test_preview_works_on_a_readonly_account(self):
        from iobox.mcp_server import preview_filter
        from iobox.providers.base import FilterCriteria

        provider = _make_provider()
        provider.preview_filter.return_value = {"total": 0, "senders": []}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="readonly")):
            result = preview_filter(from_addr="@public.digital", days=30)
        assert result == {"total": 0, "senders": []}
        provider.preview_filter.assert_called_once_with(
            FilterCriteria(from_addr="@public.digital"), 30
        )

    def test_preview_needs_a_criterion(self):
        from iobox.mcp_server import preview_filter

        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(_make_provider())):
            assert "at least one" in preview_filter()["error"]

    def test_create_refused_on_a_readonly_account(self):
        from iobox.mcp_server import create_filter

        provider = _make_provider()
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="readonly")):
            result = create_filter(from_addr="x", add_label="L")
        assert "readonly" in result["error"]
        provider.create_filter.assert_not_called()

    def test_create_passes_criteria_action_and_backfill(self):
        from iobox.mcp_server import create_filter
        from iobox.providers.base import FilterAction, FilterCriteria

        provider = _make_provider()
        provider.create_filter.return_value = {"id": "f1", "status": "created"}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="standard")):
            result = create_filter(
                from_addr="a OR b",
                add_label="gn/ingest",
                remove_inbox=True,
                apply_to_existing=True,
                days=14,
            )
        assert result == {"id": "f1", "status": "created"}
        provider.create_filter.assert_called_once_with(
            FilterCriteria(from_addr="a OR b"),
            FilterAction(add_label="gn/ingest", remove_inbox=True),
            apply_to_existing=True,
            days=14,
        )

    def test_missing_scope_comes_back_as_an_error(self):
        from iobox.mcp_server import create_filter
        from iobox.providers.base import MissingScopeError

        provider = _make_provider()
        provider.create_filter.side_effect = MissingScopeError("Re-consent needed for filters")
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = create_filter(from_addr="x", mark_read=True)
        assert result == {"error": "Re-consent needed for filters"}

    def test_unsupported_provider(self):
        from iobox.mcp_server import list_filters

        provider = _make_provider()
        provider.list_filters.side_effect = NotImplementedError(
            "Mail filters are not supported for this provider."
        )
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            assert list_filters() == [
                {"error": "Mail filters are not supported for this provider."}
            ]

    def test_delete(self):
        from iobox.mcp_server import delete_filter

        provider = _make_provider()
        provider.delete_filter.return_value = {"id": "f1", "status": "deleted"}
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="standard")):
            assert delete_filter("f1") == {"id": "f1", "status": "deleted"}


class _GmailLike(MagicMock):
    SUPPORTS_HISTORY_FILTERS = True


class TestPollEmails:
    def test_without_token_returns_a_starting_token(self):
        from iobox.mcp_server import poll_emails

        provider = _make_provider()
        provider.get_sync_state.return_value = "100"
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="readonly")):
            assert poll_emails() == {"sync_token": "100", "message_ids": []}

    def test_label_added_poll(self):
        from iobox.mcp_server import poll_emails

        provider = _GmailLike()
        provider.get_new_messages_with_token.return_value = (["old-1"], "250")
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider, mode="readonly")):
            result = poll_emails("100", label="gn/ingest", label_added=True)
        assert result == {"sync_token": "250", "message_ids": ["old-1"]}
        provider.get_new_messages_with_token.assert_called_once_with(
            "100", label="gn/ingest", history_types=["messageAdded", "labelAdded"]
        )

    def test_unfiltered_poll_calls_plain_method(self):
        from iobox.mcp_server import poll_emails

        provider = _make_provider()
        provider.get_new_messages_with_token.return_value = (["n1"], "300")
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            poll_emails("100")
        provider.get_new_messages_with_token.assert_called_once_with("100")

    def test_expired_token(self):
        from iobox.mcp_server import poll_emails

        provider = _GmailLike()
        provider.get_new_messages_with_token.return_value = None
        provider.get_sync_state.return_value = "999"
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            result = poll_emails("1", label="x")
        assert result == {"expired": True, "sync_token": "999", "message_ids": []}

    def test_label_filters_refused_for_providers_without_them(self):
        from iobox.mcp_server import poll_emails

        provider = _make_provider()  # plain MagicMock: no SUPPORTS_HISTORY_FILTERS
        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(provider)):
            assert "only supported for Gmail" in poll_emails("1", label="x")["error"]

    def test_label_added_needs_label(self):
        from iobox.mcp_server import poll_emails

        with patch(f"{MODULE}._get_workspace", return_value=_ws_with(_GmailLike())):
            assert "needs label" in poll_emails("1", label_added=True)["error"]
