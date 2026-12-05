"""
Unit tests for the root CLI (`search`, `version`, global options) and the
`email` command group.

Commands load their workspace through ``iobox.cli._common.load_workspace``;
tests patch it to return a real ``Workspace`` whose slots hold mock providers,
so fan-out, slot routing and slot-mode checks run for real.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from iobox.cli import app
from iobox.workspace import NoWorkspaceError, ProviderSlot, Workspace

runner = CliRunner()
LOAD = "iobox.cli._common.load_workspace"


def _email(mid: str, subject: str = "Hello", date_: str = "2026-03-01T10:00:00Z") -> dict:
    return {
        "message_id": mid,
        "subject": subject,
        "from_": "alice@example.com",
        "date": date_,
        "snippet": "snippet",
        "labels": ["INBOX"],
        "thread_id": f"t-{mid}",
    }


def _full(mid: str, subject: str = "Hello") -> dict:
    return {**_email(mid, subject), "body": "<p>Body</p>", "content_type": "text/html"}


def _provider(results: list[dict] | None = None) -> MagicMock:
    p = MagicMock()
    p.search_emails.return_value = results or []
    p.get_email_content.side_effect = lambda mid, *_a, **_k: _full(mid)
    p.batch_get_emails.side_effect = lambda ids, **_k: [_full(i) for i in ids]
    p.send_message.return_value = {"message_id": "sent-1", "status": "sent"}
    p.forward_message.return_value = {"message_id": "fwd-1", "status": "forwarded"}
    p.create_draft.return_value = {"message_id": "draft-1", "status": "draft_created"}
    p.send_draft.return_value = {"message_id": "sent-2", "status": "sent"}
    p.list_drafts.return_value = [{"message_id": "d1", "subject": "Draft", "snippet": "x"}]
    return p


def _ws(*slots: tuple[str, MagicMock, str]) -> Workspace:
    return Workspace(
        name="test",
        email_providers=[
            ProviderSlot(name=name, provider=p, service_id=f"google-{name}", mode=mode)
            for name, p, mode in slots
        ],
    )


def _one(results: list[dict] | None = None, mode: str = "dangerous") -> tuple[Workspace, MagicMock]:
    p = _provider(results)
    return _ws(("personal", p, mode)), p


def invoke(ws: Workspace | None, args: list[str], **kwargs):
    with patch(LOAD, return_value=ws) if ws is not None else patch(LOAD):
        return runner.invoke(app, args, **kwargs)


# ── Root ──────────────────────────────────────────────────────────────────────


class TestRoot:
    def test_version_command_and_flag(self):
        from iobox import __version__

        assert __version__ in runner.invoke(app, ["version"]).stdout
        assert __version__ in runner.invoke(app, ["--version"]).stdout

    def test_no_args_shows_help(self):
        result = runner.invoke(app, [])
        assert "email" in result.stdout and "space" in result.stdout

    def test_no_workspace_is_a_clear_error(self):
        with patch(
            LOAD, side_effect=NoWorkspaceError("No active workspace. Run `iobox space create NAME`")
        ):
            result = runner.invoke(app, ["email", "search", "x"])
        assert result.exit_code == 1
        assert "iobox space create" in result.output

    def test_space_option_selects_workspace(self):
        ws, _ = _one([])
        with patch(LOAD, return_value=ws) as load:
            runner.invoke(app, ["--space", "work", "email", "search", "x"])
        load.assert_called_once_with("work")

    def test_commands_never_sign_in_interactively(self):
        from iobox.auth_policy import interactive_auth_allowed, set_interactive_auth

        set_interactive_auth(True)
        ws, _ = _one([])
        invoke(ws, ["email", "search", "x"])
        assert interactive_auth_allowed() is False
        set_interactive_auth(True)

    def test_removed_legacy_commands_are_gone(self):
        for cmd in ("auth-status", "send", "save", "draft-create", "label", "trash", "workspace"):
            assert runner.invoke(app, [cmd, "--help"]).exit_code != 0, cmd


class TestCrossTypeSearch:
    def test_search_prints_each_type_with_slot(self):
        ws = Workspace(name="t")
        ws.search = MagicMock(
            return_value=[
                {
                    "resource_type": "email",
                    "title": "Mail",
                    "id": "m1",
                    "slot": "personal",
                    "created_at": "2026-03-01T10:00:00Z",
                },
                {
                    "resource_type": "event",
                    "title": "Standup",
                    "id": "e1",
                    "slot": "personal-cal",
                    "start": "2026-03-02T09:00:00Z",
                },
            ]
        )
        result = invoke(ws, ["search", "plan", "--types", "email,event", "-n", "5"])
        assert result.exit_code == 0, result.output
        ws.search.assert_called_once_with("plan", types=["email", "event"], max_results_per_type=5)
        assert "Mail" in result.stdout and "personal-cal" in result.stdout

    def test_search_rejects_unknown_type(self):
        result = invoke(Workspace(name="t"), ["search", "x", "--types", "email,video"])
        assert result.exit_code == 1
        assert "video" in result.output


# ── Search & read ─────────────────────────────────────────────────────────────


class TestEmailSearch:
    def test_fans_out_and_shows_slot(self):
        a, b = _provider([_email("m1", "From A")]), _provider([_email("m2", "From B")])
        ws = _ws(("a", a, "readonly"), ("b", b, "readonly"))
        result = invoke(ws, ["email", "search", "invoice"])
        assert result.exit_code == 0, result.output
        assert "From A" in result.stdout and "From B" in result.stdout
        assert "[a]" in result.stdout and "[b]" in result.stdout
        q = a.search_emails.call_args[0][0]
        assert q.text == "invoice" and q.max_results == 10
        assert q.after == date.today() - timedelta(days=7)

    def test_provider_limits_to_one_slot(self):
        a, b = _provider([_email("m1")]), _provider([_email("m2")])
        result = invoke(
            _ws(("a", a, "readonly"), ("b", b, "readonly")),
            ["email", "search", "x", "--provider", "b"],
        )
        assert result.exit_code == 0
        a.search_emails.assert_not_called()
        b.search_emails.assert_called_once()

    def test_unknown_provider_errors(self):
        ws, _ = _one([])
        result = invoke(ws, ["email", "search", "x", "--provider", "nope"])
        assert result.exit_code == 1
        assert "Available: personal" in result.output

    def test_failed_slot_is_reported_but_others_shown(self):
        good = _provider([_email("m1", "Good")])
        bad = _provider()
        bad.search_emails.side_effect = RuntimeError("token revoked")
        result = invoke(
            _ws(("good", good, "readonly"), ("bad", bad, "readonly")), ["email", "search", "x"]
        )
        assert result.exit_code == 0
        assert "Good" in result.stdout
        assert "bad failed: token revoked" in result.output

    def test_no_results(self):
        ws, _ = _one([])
        assert "No emails found" in invoke(ws, ["email", "search", "x"]).stdout

    def test_include_spam_trash_and_inclusive_before(self):
        ws, p = _one([])
        invoke(
            ws,
            [
                "email",
                "search",
                "x",
                "--include-spam-trash",
                "--after",
                "2026-01-01",
                "--before",
                "2026/01/31",
            ],
        )
        q = p.search_emails.call_args[0][0]
        assert q.include_spam_trash is True
        assert q.after == date(2026, 1, 1)
        assert q.before == date(2026, 2, 1)  # end date is inclusive

    def test_bad_date_is_a_clean_error(self):
        ws, _ = _one([])
        result = invoke(ws, ["email", "search", "x", "--after", "yesterday"])
        assert result.exit_code == 1
        assert "Invalid date" in result.output


class TestEmailGet:
    def test_prints_markdown(self):
        ws, p = _one()
        result = invoke(ws, ["email", "get", "m1"])
        assert result.exit_code == 0, result.output
        assert "subject: Hello" in result.stdout
        p.get_email_content.assert_called_once_with("m1", "text/html")

    def test_ambiguous_without_provider(self):
        ws = _ws(("a", _provider(), "readonly"), ("b", _provider(), "readonly"))
        result = invoke(ws, ["email", "get", "m1"])
        assert result.exit_code == 1
        assert "several email accounts (a, b)" in result.output


# ── Save ──────────────────────────────────────────────────────────────────────


class TestEmailSave:
    def test_requires_exactly_one_target(self, tmp_path):
        ws, _ = _one()
        for args in ([], ["m1", "--query", "x"], ["--thread", "t", "-q", "x"]):
            result = invoke(ws, ["email", "save", *args, "-o", str(tmp_path)])
            assert result.exit_code == 1, args
            assert "exactly one" in result.output

    def test_single_message(self, tmp_path):
        ws, p = _one()
        result = invoke(ws, ["email", "save", "m1", "-o", str(tmp_path)])
        assert result.exit_code == 0, result.output
        saved = list(tmp_path.glob("*.md"))
        assert len(saved) == 1
        assert "message_id: m1" in saved[0].read_text()

    def test_plain_prefers_text(self, tmp_path):
        ws, p = _one()
        invoke(ws, ["email", "save", "m1", "--plain", "-o", str(tmp_path)])
        p.get_email_content.assert_called_once_with("m1", "text/plain")

    def test_thread(self, tmp_path):
        ws, p = _one()
        p.get_thread.return_value = [_full("m1", "Plan"), _full("m2", "Re: Plan")]
        result = invoke(ws, ["email", "save", "--thread", "t1", "-o", str(tmp_path)])
        assert result.exit_code == 0, result.output
        assert (tmp_path / "plan_t1.md").exists()

    def test_attachments_downloaded_with_slot_provider(self, tmp_path):
        ws, p = _one()
        p.get_email_content.side_effect = lambda mid, *_: {
            **_full(mid),
            "attachments": [{"id": "a1", "filename": "f.pdf", "mime_type": "application/pdf"}],
        }
        p.download_attachment.return_value = b"%PDF"
        result = invoke(ws, ["email", "save", "m1", "--attachments", "-o", str(tmp_path)])
        assert result.exit_code == 0, result.output
        p.download_attachment.assert_called_once_with("m1", "a1")

    def test_batch_routes_each_message_to_its_slot(self, tmp_path):
        a, b = _provider([_email("m1")]), _provider([_email("m2")])
        ws = _ws(("a", a, "readonly"), ("b", b, "readonly"))
        result = invoke(ws, ["email", "save", "-q", "x", "-o", str(tmp_path)])
        assert result.exit_code == 0, result.output
        a.batch_get_emails.assert_called_once_with(["m1"], preferred_content_type="text/html")
        b.batch_get_emails.assert_called_once_with(["m2"], preferred_content_type="text/html")
        assert len(list(tmp_path.glob("*.md"))) == 2

    def test_batch_skips_already_saved(self, tmp_path):
        ws, p = _one([_email("m1")])
        invoke(ws, ["email", "save", "-q", "x", "-o", str(tmp_path)])
        p.batch_get_emails.reset_mock()
        result = invoke(ws, ["email", "save", "-q", "x", "-o", str(tmp_path)])
        assert "Skipping already saved email: m1" in result.stdout
        p.batch_get_emails.assert_not_called()

    def test_batch_failed_message_exits_1(self, tmp_path):
        ws, p = _one([_email("m1")])
        p.batch_get_emails.side_effect = lambda ids, **_k: [{"message_id": "m1", "error": "boom"}]
        result = invoke(ws, ["email", "save", "-q", "x", "-o", str(tmp_path)])
        assert result.exit_code == 1
        assert "boom" in result.output


class TestSync:
    def _state(self, out: Path):
        from iobox.processing.file_manager import SyncState

        state = SyncState(str(out))
        state.load()
        return state

    def test_first_run_records_query_and_ids(self, tmp_path):
        ws, _ = _one([_email("m1")])
        result = invoke(ws, ["email", "save", "-q", "from:x", "--sync", "-o", str(tmp_path)])
        assert result.exit_code == 0, result.output
        state = self._state(tmp_path)
        assert state.query == "from:x"
        assert state.is_synced("m1")

    def test_incremental_run_narrows_window(self, tmp_path):
        ws, p = _one([_email("m1")])
        invoke(ws, ["email", "save", "-q", "from:x", "--sync", "-o", str(tmp_path)])
        result = invoke(
            ws, ["email", "save", "-q", "from:x", "--sync", "-d", "30", "-o", str(tmp_path)]
        )
        assert "Incremental sync" in result.stdout
        assert p.search_emails.call_args[0][0].after > date.today() - timedelta(days=30)

    def test_truncated_results_do_not_advance(self, tmp_path):
        ws, _ = _one([_email("m1"), _email("m2")])
        result = invoke(ws, ["email", "save", "-q", "x", "--sync", "-n", "2", "-o", str(tmp_path)])
        assert "Sync window not advanced" in result.stdout

    def test_failed_slot_does_not_advance(self, tmp_path):
        good = _provider([_email("m1")])
        bad = _provider()
        bad.search_emails.side_effect = RuntimeError("down")
        ws = _ws(("good", good, "readonly"), ("bad", bad, "readonly"))
        result = invoke(ws, ["email", "save", "-q", "x", "--sync", "-o", str(tmp_path)])
        assert "Sync window not advanced" in result.stdout


# ── Send, forward, drafts ─────────────────────────────────────────────────────


class TestSend:
    @pytest.fixture(autouse=True)
    def _dangerous(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")

    def test_send_body(self):
        ws, p = _one()
        result = invoke(
            ws, ["email", "send", "-t", "bob@x.com", "-s", "Hi", "-b", "Hello", "--cc", "c@x.com"]
        )
        assert result.exit_code == 0, result.output
        p.send_message.assert_called_once_with(
            to="bob@x.com",
            subject="Hi",
            body="Hello",
            cc="c@x.com",
            bcc=None,
            content_type="plain",
            attachments=None,
        )
        assert "sent-1" in result.stdout

    def test_body_file_html_by_extension(self, tmp_path):
        f = tmp_path / "body.html"
        f.write_text("<b>x</b>")
        ws, p = _one()
        invoke(ws, ["email", "send", "-t", "b@x.com", "-s", "S", "-f", str(f)])
        assert p.send_message.call_args.kwargs["content_type"] == "html"
        assert p.send_message.call_args.kwargs["body"] == "<b>x</b>"

    @pytest.mark.parametrize(
        "args, message",
        [
            ([], "exactly one of --body"),
            (["-b", "x", "-f", "y"], "exactly one of --body"),
            (["-f", "/no/such/file"], "File not found"),
            (["-b", "x", "--attach", "/no/such"], "Attachment file not found"),
        ],
    )
    def test_validation(self, args, message):
        ws, p = _one()
        result = invoke(ws, ["email", "send", "-t", "b@x.com", "-s", "S", *args])
        assert result.exit_code == 1
        assert message in result.output
        p.send_message.assert_not_called()

    def test_provider_error_is_reported(self):
        ws, p = _one()
        p.send_message.side_effect = RuntimeError("quota")
        result = invoke(ws, ["email", "send", "-t", "b@x.com", "-s", "S", "-b", "x"])
        assert result.exit_code == 1
        assert "quota" in result.output


class TestForward:
    @pytest.fixture(autouse=True)
    def _dangerous(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")

    def test_single(self):
        ws, p = _one()
        result = invoke(ws, ["email", "forward", "m1", "--to", "bob@x.com", "--note", "FYI"])
        assert result.exit_code == 0, result.output
        p.forward_message.assert_called_once_with(message_id="m1", to="bob@x.com", comment="FYI")

    def test_needs_exactly_one_target(self):
        ws, _ = _one()
        for args in ([], ["m1", "-q", "x"]):
            assert invoke(ws, ["email", "forward", *args, "--to", "b@x.com"]).exit_code == 1

    def test_batch_prompts_and_can_abort(self):
        ws, p = _one([_email("m1"), _email("m2")])
        result = invoke(ws, ["email", "forward", "-q", "x", "--to", "bob@x.com"], input="n\n")
        assert "Forward 2 email(s) to bob@x.com?" in result.output
        p.forward_message.assert_not_called()

    def test_batch_yes_routes_per_slot_and_reports_failures(self):
        a, b = _provider([_email("m1")]), _provider([_email("m2")])
        b.forward_message.side_effect = RuntimeError("nope")
        ws = _ws(("a", a, "dangerous"), ("b", b, "dangerous"))
        result = invoke(ws, ["email", "forward", "-q", "x", "--to", "z@x.com", "-y"])
        assert result.exit_code == 1
        a.forward_message.assert_called_once_with(message_id="m1", to="z@x.com", comment=None)
        assert "Failed m2 (b): nope" in result.output
        assert "Forwarded 1 email(s)" in result.stdout


class TestDrafts:
    @pytest.fixture(autouse=True)
    def _dangerous(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")

    def test_create(self):
        ws, p = _one()
        result = invoke(ws, ["email", "draft", "create", "-t", "b@x.com", "-s", "S", "-b", "x"])
        assert result.exit_code == 0, result.output
        assert "draft-1" in result.stdout
        assert p.create_draft.call_args.kwargs["subject"] == "S"

    def test_list(self):
        ws, p = _one()
        result = invoke(ws, ["email", "draft", "list", "-n", "5"])
        assert "d1" in result.stdout
        p.list_drafts.assert_called_once_with(max_results=5)

    def test_send_and_delete_take_positional_id(self):
        ws, p = _one()
        assert invoke(ws, ["email", "draft", "send", "d1"]).exit_code == 0
        p.send_draft.assert_called_once_with("d1")
        assert invoke(ws, ["email", "draft", "delete", "d1"]).exit_code == 0
        p.delete_draft.assert_called_once_with("d1")


# ── Labels & trash ────────────────────────────────────────────────────────────


class TestLabel:
    def test_single_message(self):
        ws, p = _one()
        result = invoke(ws, ["email", "label", "m1", "--mark-read", "--add", "Receipts"])
        assert result.exit_code == 0, result.output
        p.mark_read.assert_called_once_with("m1", True)
        p.add_tag.assert_called_once_with("m1", "Receipts")

    def test_needs_an_operation(self):
        ws, _ = _one()
        result = invoke(ws, ["email", "label", "m1"])
        assert result.exit_code == 1
        assert "at least one change" in result.output

    @pytest.mark.parametrize("flags", [["--mark-read", "--mark-unread"], ["--star", "--unstar"]])
    def test_contradictory_flags(self, flags):
        ws, p = _one()
        result = invoke(ws, ["email", "label", "m1", *flags])
        assert result.exit_code == 1
        assert "cannot be used together" in result.output

    def test_batch_confirms_unless_yes(self):
        ws, p = _one([_email("m1")])
        invoke(ws, ["email", "label", "-q", "x", "--star"], input="n\n")
        p.set_star.assert_not_called()
        result = invoke(ws, ["email", "label", "-q", "x", "--star", "-y"])
        assert result.exit_code == 0, result.output
        p.set_star.assert_called_once_with("m1", True)


class TestTrash:
    @pytest.fixture(autouse=True)
    def _dangerous(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "dangerous")

    def test_single(self):
        ws, p = _one()
        assert invoke(ws, ["email", "trash", "m1"]).exit_code == 0
        p.trash.assert_called_once_with("m1")

    def test_batch_confirm(self):
        ws, p = _one([_email("m1"), _email("m2")])
        result = invoke(ws, ["email", "trash", "-q", "x"], input="y\n")
        assert "Trash 2 email(s)?" in result.output
        assert p.trash.call_count == 2

    def test_untrash_single(self):
        ws, p = _one()
        assert invoke(ws, ["email", "untrash", "m1"]).exit_code == 0
        p.untrash.assert_called_once_with("m1")

    def test_trash_search_excludes_trash(self):
        ws, p = _one([_email("m1")])
        invoke(ws, ["email", "trash", "-q", "from:x", "-y"])
        assert p.search_emails.call_args[0][0].include_spam_trash is False

    def test_untrash_batch_searches_only_the_trash(self):
        ws, p = _one([_email("m1")])
        invoke(ws, ["email", "untrash", "-q", "from:x", "-y"])
        q = p.search_emails.call_args[0][0]
        assert (q.text, q.in_trash, q.include_spam_trash) == ("from:x", True, True)
        p.untrash.assert_called_once_with("m1")


# ── Access modes ──────────────────────────────────────────────────────────────


class TestGlobalMode:
    def test_default_mode_is_standard(self):
        ws, _ = _one()
        assert invoke(ws, ["email", "label", "m1", "--star"]).exit_code == 0
        result = invoke(ws, ["email", "send", "-t", "a@x.com", "-s", "S", "-b", "x"])
        assert result.exit_code == 1
        assert "Use --mode dangerous" in result.output

    @pytest.mark.parametrize(
        "args, needed",
        [
            (["email", "label", "m1", "--star"], "standard"),
            (["email", "untrash", "m1"], "standard"),
            (["email", "draft", "create", "-t", "a", "-s", "b", "-b", "c"], "standard"),
            (["email", "trash", "m1"], "dangerous"),
            (["email", "draft", "send", "d1"], "dangerous"),
            (["email", "forward", "m1", "--to", "a@x.com"], "dangerous"),
        ],
    )
    def test_readonly_blocks_writes_with_lowest_mode_hint(self, args, needed):
        ws, p = _one()
        result = invoke(ws, ["--mode", "readonly", *args])
        assert result.exit_code == 1
        assert f"Use --mode {needed}" in result.output

    def test_readonly_allows_reads(self):
        ws, _ = _one([_email("m1")])
        assert invoke(ws, ["--mode", "readonly", "email", "search", "x"]).exit_code == 0
        assert invoke(ws, ["--mode", "readonly", "email", "draft", "list"]).exit_code == 0

    def test_mode_from_env(self, monkeypatch):
        monkeypatch.setenv("IOBOX_MODE", "readonly")
        ws, _ = _one()
        assert invoke(ws, ["email", "trash", "m1"]).exit_code == 1

    def test_invalid_mode(self):
        result = runner.invoke(app, ["--mode", "admin", "version"])
        assert result.exit_code == 1
        assert "Invalid mode" in result.output


class TestSlotMode:
    def test_readonly_account_refuses_label(self):
        ws, p = _one(mode="readonly")
        result = invoke(ws, ["email", "label", "m1", "--star"])
        assert result.exit_code == 1
        assert "'personal' is a readonly account" in result.output
        assert "iobox space mode google-personal standard" in result.output
        p.set_star.assert_not_called()

    def test_standard_account_refuses_send_even_in_dangerous_mode(self):
        ws, p = _one(mode="standard")
        result = invoke(
            ws, ["--mode", "dangerous", "email", "send", "-t", "a", "-s", "b", "-b", "c"]
        )
        assert result.exit_code == 1
        assert "needs dangerous" in result.output
        p.send_message.assert_not_called()

    def test_batch_checks_each_messages_slot(self):
        ro, rw = _provider([_email("m1")]), _provider([_email("m2")])
        ws = _ws(("ro", ro, "readonly"), ("rw", rw, "standard"))
        result = invoke(ws, ["email", "label", "-q", "x", "--star", "-y"])
        assert result.exit_code == 1
        ro.set_star.assert_not_called()
        rw.set_star.assert_called_once_with("m2", True)
        assert "Failed m1 (ro)" in result.output


class TestHelpOnBlockedCommands:
    def test_help_on_blocked_subcommand(self):
        result = runner.invoke(app, ["--mode", "readonly", "email", "send", "--help"])
        assert result.exit_code == 0
        assert "Compose and send" in result.stdout

    def test_help_on_blocked_nested_subcommand(self):
        result = runner.invoke(app, ["--mode", "readonly", "email", "draft", "send", "--help"])
        assert result.exit_code == 0
        assert "Send an existing draft" in result.stdout

    def test_help_as_option_value_does_not_bypass_gate(self):
        result = runner.invoke(
            app, ["--mode", "readonly", "email", "send", "-t", "a", "-s", "b", "--body", "--help"]
        )
        assert result.exit_code == 1
        assert "not allowed" in result.output


class TestProviderErrorsAreClean:
    def test_thread_not_found_is_an_error_not_a_traceback(self, tmp_path):
        ws, p = _one()
        p.get_thread.side_effect = RuntimeError("404 not found")
        result = invoke(ws, ["email", "save", "--thread", "t1", "-o", str(tmp_path)])
        assert result.exit_code == 1
        assert "Could not fetch thread t1: 404 not found" in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)

    def test_verbose_search_shows_thread(self):
        ws, _ = _one([_email("m1")])
        assert "Thread: t-m1" in invoke(ws, ["email", "search", "x", "--verbose"]).stdout


# ── Filters and polling ───────────────────────────────────────────────────────


class TestFiltersCli:
    def test_preview_prints_senders_without_bodies(self):
        ws, p = _one(mode="readonly")
        p.preview_filter.return_value = {
            "query": "from:@public.digital",
            "days": 90,
            "total": 2,
            "truncated": False,
            "senders": [
                {
                    "sender": "news@public.digital",
                    "names": ["Public Digital"],
                    "count": 2,
                    "samples": [{"subject": "Issue 1", "date": "2026-12-01T09:00:00Z"}],
                }
            ],
        }
        result = invoke(
            ws, ["--mode", "readonly", "email", "filters", "preview", "--from", "@public.digital"]
        )
        assert result.exit_code == 0, result.output
        assert "news@public.digital (Public Digital)" in result.stdout
        assert "Issue 1" in result.stdout
        assert "2 message(s) in the last 90 days from 1 sender(s)" in result.stdout

    def test_preview_needs_a_criterion(self):
        ws, _ = _one()
        result = invoke(ws, ["email", "filters", "preview"])
        assert result.exit_code == 1

    def test_create_is_blocked_in_readonly_mode(self):
        ws, p = _one()
        result = invoke(
            ws, ["--mode", "readonly", "email", "filters", "create", "--from", "x", "--label", "L"]
        )
        assert result.exit_code == 1
        assert "--mode standard" in result.output
        p.create_filter.assert_not_called()

    def test_create_refused_for_readonly_account(self):
        ws, p = _one(mode="readonly")
        result = invoke(ws, ["email", "filters", "create", "--from", "x", "--label", "L"])
        assert result.exit_code == 1
        p.create_filter.assert_not_called()

    def test_create_with_backfill(self):
        from iobox.providers.base import FilterAction, FilterCriteria

        ws, p = _one(mode="standard")
        p.create_filter.return_value = {
            "id": "f1",
            "criteria": {"from": "@x.org"},
            "action": {"add_labels": ["gn/ingest"], "remove_inbox": True},
            "status": "created",
            "applied_count": 7,
            "applied_days": 30,
        }
        result = invoke(
            ws,
            [
                "email", "filters", "create", "--from", "@x.org", "--label", "gn/ingest",
                "--skip-inbox", "--apply-existing", "--days", "30",
            ],
        )  # fmt: skip
        assert result.exit_code == 0, result.output
        p.create_filter.assert_called_once_with(
            FilterCriteria(from_addr="@x.org"),
            FilterAction(add_label="gn/ingest", remove_inbox=True),
            apply_to_existing=True,
            days=30,
        )
        assert "Created filter" in result.stdout
        assert "label gn/ingest, skip inbox" in result.stdout
        assert "Labelled 7 existing message(s) from the last 30 days" in result.stdout

    def test_missing_scope_is_a_clean_error(self):
        from iobox.providers.base import MissingScopeError

        ws, p = _one(mode="standard")
        p.create_filter.side_effect = MissingScopeError(
            "Re-consent needed for filters: run `iobox space login a@x.com`"
        )
        result = invoke(ws, ["email", "filters", "create", "--from", "x", "--mark-read"])
        assert result.exit_code == 1
        assert "Re-consent needed for filters" in result.output

    def test_list_and_delete(self):
        ws, p = _one(mode="standard")
        p.list_filters.return_value = [
            {"id": "f1", "criteria": {"from": "a@x.com"}, "action": {"never_spam": True}}
        ]
        listed = invoke(ws, ["email", "filters", "list"])
        assert "ID: f1" in listed.stdout and "never spam" in listed.stdout
        deleted = invoke(ws, ["email", "filters", "delete", "f1"])
        assert deleted.exit_code == 0
        p.delete_filter.assert_called_once_with("f1")

    def test_not_supported(self):
        ws, p = _one()
        p.list_filters.side_effect = NotImplementedError("Mail filters are not supported")
        result = invoke(ws, ["email", "filters", "list"])
        assert result.exit_code == 1 and "not supported" in result.output


class TestPollCli:
    def test_start_token(self):
        ws, p = _one(mode="readonly")
        p.get_sync_state.return_value = "100"
        result = invoke(ws, ["--mode", "readonly", "email", "poll"])
        assert result.exit_code == 0 and "Sync token: 100" in result.stdout

    def test_label_added_poll(self):
        class GmailLike(MagicMock):
            SUPPORTS_HISTORY_FILTERS = True

        p = GmailLike()
        p.get_new_messages_with_token.return_value = (["old-1"], "250")
        ws = _ws(("personal", p, "readonly"))
        result = invoke(
            ws, ["email", "poll", "--since", "100", "--label", "gn/ingest", "--label-added"]
        )
        assert result.exit_code == 0, result.output
        assert "old-1" in result.stdout and "Sync token: 250" in result.stdout
        p.get_new_messages_with_token.assert_called_once_with(
            "100", label="gn/ingest", history_types=["messageAdded", "labelAdded"]
        )

    def test_expired(self):
        ws, p = _one()
        p.get_new_messages_with_token.return_value = None
        p.get_sync_state.return_value = "999"
        result = invoke(ws, ["email", "poll", "--since", "1"])
        assert result.exit_code == 2 and "expired" in result.output

    def test_label_needs_gmail(self):
        ws, _ = _one()
        result = invoke(ws, ["email", "poll", "--since", "1", "--label", "x"])
        assert result.exit_code == 1 and "only supported for Gmail" in result.output
