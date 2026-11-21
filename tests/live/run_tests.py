#!/usr/bin/env python3
"""
Live integration tests for the iobox CLI against a real Google account.

Runs each scenario as a subprocess and prints a pass/fail summary. Every
command targets one email account (slot) of a workspace:

    IOBOX_HOME=~/kimchi.iobox IOBOX_LIVE_SLOT=tim.ainge-gmail python tests/live/run_tests.py

* ``IOBOX_HOME`` — the iobox home holding the workspace (default ``~/.iobox``).
* ``IOBOX_LIVE_SLOT`` — the email slot to test (see ``iobox space status``);
  optional when the active workspace has a single email account.
* ``--read-only`` — skip Section B (sending, drafts, labels, trash).

Section B sends mail to the account itself, so the account must be signed in
and in ``dangerous`` mode (``iobox space mode <slot> dangerous``). Every message
it creates carries ``[iobox-test-<session>]`` in the subject; remove them with
``python tests/live/cleanup.py``. Section C (space management) runs in a
throwaway ``IOBOX_HOME`` and never touches the real one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

SESSION_ID = uuid.uuid4().hex[:8]
TAG = f"[iobox-test-{SESSION_ID}]"

GREEN, RED, YELLOW, BOLD, RESET = "\033[92m", "\033[91m", "\033[93m", "\033[1m", "\033[0m"


@dataclass
class Result:
    name: str
    passed: bool
    detail: str = ""

    @property
    def skipped(self) -> bool:
        return self.passed and self.detail.startswith("SKIP")


class Failed(AssertionError):
    pass


# ── Helpers ───────────────────────────────────────────────────────────────────


def run(
    *args: str, env: dict[str, str] | None = None, stdin: str | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["iobox", *args],
        capture_output=True,
        text=True,
        input=stdin,
        timeout=180,
        env={**os.environ, **(env or {})},
    )


def ok(proc: subprocess.CompletedProcess, *expected: str) -> str:
    if proc.returncode != 0:
        raise Failed(f"exit {proc.returncode}\nstdout: {proc.stdout}\nstderr: {proc.stderr}")
    for text in expected:
        if text not in proc.stdout:
            raise Failed(f"expected {text!r} in output:\n{proc.stdout}")
    return proc.stdout


def ids_in(output: str, prefix: str) -> list[str]:
    """IDs from lines like ``ID:   abc  [slot]`` (email) or ``id: abc`` (events/files)."""
    found = []
    for line in output.splitlines():
        line = line.strip()
        if line.startswith(prefix):
            found.append(line[len(prefix) :].split()[0])
    return found


def scenario(name: str, fn: Callable[[], str | None]) -> Result:
    try:
        detail = fn() or ""
        return Result(name, True, detail)
    except (Failed, RuntimeError) as exc:
        return Result(name, False, str(exc))


def skip(reason: str) -> str:
    return f"SKIP — {reason}"


# ── Target account ────────────────────────────────────────────────────────────


@dataclass
class Target:
    slot: str
    account: str
    mode: str
    has_calendar: bool
    has_drive: bool


def find_target() -> Target:
    """Resolve the email slot under test from the active workspace."""
    import iobox.space_config as sc

    space = sc.get_active_space()
    if not space:
        raise RuntimeError(f"No active workspace in {sc.IOBOX_HOME}; run `iobox space create`.")
    config = sc.load_space(space)
    wanted = os.environ.get("IOBOX_LIVE_SLOT")
    email_entries = [e for e in config.services if "email" in e.scopes]
    if wanted:
        email_entries = [e for e in email_entries if e.slug == wanted]
    if len(email_entries) != 1:
        names = ", ".join(e.slug for e in config.services if "email" in e.scopes)
        raise RuntimeError(f"Set IOBOX_LIVE_SLOT to one email slot of '{space}': {names}")
    entry = email_entries[0]
    if not sc.is_authenticated(entry):
        raise RuntimeError(
            f"{entry.slug} is not signed in; run `iobox space login {entry.number}`."
        )
    return Target(
        slot=entry.slug,
        account=entry.account,
        mode=entry.mode,
        has_calendar="calendar" in entry.scopes,
        has_drive="drive" in entry.scopes,
    )


# ── Section A: reads ──────────────────────────────────────────────────────────


def section_a(t: Target, tmp: Path) -> tuple[list[Result], str | None]:
    em = ["email"]
    p = ["--provider", t.slot]
    results = [
        scenario("space-status", lambda: ok(run("space", "status"), t.slot) and None),
        scenario(
            "email-search",
            lambda: ok(run(*em, "search", "in:inbox", "-n", "5", *p), "Found") and None,
        ),
        scenario(
            "email-search-verbose",
            lambda: (
                ok(
                    run(*em, "search", "in:inbox", "-n", "3", "-d", "30", "--verbose", *p),
                    "Labels:",
                )
                and None
            ),
        ),
        scenario(
            "email-search-window",
            lambda: (
                ok(
                    run(
                        *em,
                        "search",
                        "in:inbox",
                        "--after",
                        "2025-01-01",
                        "--before",
                        "2025-12-31",
                        *p,
                    )
                )
                and None
            ),
        ),
        scenario(
            "email-search-spam-trash",
            lambda: (
                ok(run(*em, "search", "in:anywhere", "-n", "3", "--include-spam-trash", *p))
                and None
            ),
        ),
        scenario("search-cross-type", lambda: ok(run("search", "the", "-n", "3")) and None),
    ]

    out = ok(run(*em, "search", "in:inbox", "-n", "1", "-d", "30", "--verbose", *p))
    sample = (ids_in(out, "ID:") or [None])[0]
    thread = (ids_in(out, "Thread:") or [None])[0]

    def save_single() -> str | None:
        if not sample:
            return skip("no inbox message in the last 30 days")
        ok(run(*em, "save", sample, "-o", str(tmp / "single"), *p), "Saved email to")
        if not list((tmp / "single").glob("*.md")):
            raise Failed("no .md file written")
        return None

    def save_plain() -> str | None:
        if not sample:
            return skip("no inbox message in the last 30 days")
        ok(run(*em, "save", sample, "--plain", "-o", str(tmp / "plain"), *p), "Saved email to")
        return None

    def save_thread() -> str | None:
        if not thread:
            return skip("no inbox message in the last 30 days")
        ok(run(*em, "save", "--thread", thread, "-o", str(tmp / "thread"), *p), "Saved thread to")
        return None

    def save_sync() -> str | None:
        args = (
            *em,
            "save",
            "-q",
            "in:inbox",
            "-n",
            "3",
            "-d",
            "7",
            "--sync",
            "-o",
            str(tmp / "sync"),
            *p,
        )
        ok(run(*args))
        second = ok(run(*args))
        if "Skipping already saved" not in second and "No emails found" not in second:
            raise Failed(f"second sync run saved again:\n{second}")
        return None

    results += [
        scenario("email-save", save_single),
        scenario("email-save-plain", save_plain),
        scenario(
            "email-save-batch",
            lambda: (
                ok(
                    run(
                        *em,
                        "save",
                        "-q",
                        "in:inbox",
                        "-n",
                        "3",
                        "-d",
                        "30",
                        "-o",
                        str(tmp / "batch"),
                        *p,
                    ),
                    "Saved",
                )
                and None
            ),
        ),
        scenario(
            "email-save-attachments",
            lambda: (
                ok(
                    run(
                        *em,
                        "save",
                        "-q",
                        "has:attachment",
                        "-n",
                        "1",
                        "-d",
                        "90",
                        "--attachments",
                        "-o",
                        str(tmp / "att"),
                        *p,
                    )
                )
                and None
            ),
        ),
        scenario("email-save-thread", save_thread),
        scenario("email-save-sync", save_sync),
        scenario("email-draft-list", lambda: ok(run(*em, "draft", "list", "-n", "5", *p)) and None),
    ]
    return results, sample


# ── Section B: writes (to self only) ──────────────────────────────────────────


def section_b(t: Target, tmp: Path, sample: str | None) -> list[Result]:
    if t.mode != "dangerous":
        reason = f"{t.slot} is a {t.mode} account; run `iobox space mode {t.slot} dangerous`"
        return [Result("section-b", True, skip(reason))]
    d = ["--mode", "dangerous", "email"]
    p = ["--provider", t.slot]
    me = t.account

    def send(kind: str, *extra: str) -> str | None:
        ok(run(*d, "send", "-t", me, "-s", f"{TAG} {kind} test", *extra, *p), "Sent from")
        return None

    attachment = tmp / "test-attachment.txt"
    attachment.write_text("Attachment from iobox live tests.")

    def forward() -> str | None:
        if not sample:
            return skip("no sample message")
        ok(run(*d, "forward", sample, "--to", me, "--note", TAG, *p), "Forwarded")
        return None

    def drafts() -> str | None:
        out = ok(
            run(*d, "draft", "create", "-t", me, "-s", f"{TAG} Draft", "-b", "Draft body", *p),
            "Draft created",
        )
        draft_id = out.rsplit("Draft ID:", 1)[1].strip()
        listed = ok(run(*d, "draft", "list", "-n", "50", *p))
        ok(run(*d, "draft", "delete", draft_id, *p), "Deleted draft")
        return "" if TAG in listed else "draft not on the first page of the list"

    def labels() -> str | None:
        if not sample:
            return skip("no sample message")
        for flag, undo in (("--star", "--unstar"), ("--mark-read", "--mark-unread")):
            ok(run(*d, "label", sample, flag, *p), "Updated")
            ok(run(*d, "label", sample, undo, *p), "Updated")
        return None

    def trash_cycle() -> str | None:
        send("Trash", "-b", "Trash/untrash test")
        subject_q = f'subject:"{TAG} Trash test"'
        msg_id = None
        for _ in range(4):
            time.sleep(5)  # Gmail needs a moment to index the new message
            msg_id = (ids_in(ok(run(*d, "search", subject_q, "-d", "1", *p)), "ID:") or [None])[0]
            if msg_id:
                break
        if not msg_id:
            raise Failed("sent test message never appeared in search")
        ok(run(*d, "trash", msg_id, *p), "Trashed")
        ok(run(*d, "untrash", msg_id, *p), "Restored")
        return None

    return [
        scenario("email-send-plain", lambda: send("Plain", "-b", "Plain text body")),
        scenario("email-send-html", lambda: send("HTML", "-b", "<h1>Hello</h1>", "--html")),
        scenario(
            "email-send-attachment",
            lambda: send("Attachment", "-b", "See attached", "--attach", str(attachment)),
        ),
        scenario("email-forward", forward),
        scenario("email-drafts", drafts),
        scenario("email-labels", labels),
        scenario("email-trash-untrash", trash_cycle),
    ]


# ── Section C: space management (throwaway home) ──────────────────────────────


def section_c(tmp: Path) -> list[Result]:
    env = {"IOBOX_HOME": str(tmp / "throwaway-home")}

    def flow() -> str | None:
        ok(run("space", "create", "live-test", env=env), "set it as active")
        ok(run("space", "create", "other", env=env))
        ok(run("space", "list", env=env), "live-test (active)", "other")
        ok(run("space", "use", "other", env=env), "Active space set to 'other'")
        ok(run("space", "status", env=env), "No accounts yet")
        if run("email", "search", "x", env=env).returncode == 0:
            raise Failed("email search succeeded in a space with no accounts")
        return None

    return [scenario("space-lifecycle", flow)]


# ── Sections D/E: calendar and files (if the account has them) ────────────────


def section_d(t: Target, tmp: Path) -> list[Result]:
    if not t.has_calendar:
        return [Result("events", True, skip(f"{t.slot} has no calendar scope"))]
    cal = ["--provider", f"{t.slot}-cal"]
    after, before = date.today().isoformat(), (date.today() + timedelta(days=60)).isoformat()

    def flow() -> str | None:
        out = ok(run("events", "list", "--after", after, "--before", before, "-n", "5", *cal))
        event_ids = ids_in(out, "id:")
        if not event_ids:
            return skip("no events in the next 60 days")
        ok(run("events", "get", event_ids[0], *cal), "title:")
        ok(run("events", "save", event_ids[0], "-o", str(tmp / "events"), *cal), "Saved to")
        return None

    return [scenario("events", flow)]


def section_e(t: Target, tmp: Path) -> list[Result]:
    if not t.has_drive:
        return [Result("files", True, skip(f"{t.slot} has no drive scope"))]
    drv = ["--provider", f"{t.slot}-drive"]

    def flow() -> str | None:
        file_ids = ids_in(ok(run("files", "list", "report", "-n", "3", *drv)), "id:")
        if not file_ids:
            return skip("no files match 'report'")
        ok(run("files", "get", file_ids[0], *drv))
        ok(run("files", "save", file_ids[0], "-o", str(tmp / "files"), *drv), "Saved to")
        return None

    return [scenario("files", flow)]


# ── Runner ────────────────────────────────────────────────────────────────────


def main() -> None:
    read_only = "--read-only" in sys.argv[1:]
    print(f"{BOLD}iobox live tests{RESET}  session {SESSION_ID}  tag {TAG}")
    try:
        target = find_target()
    except Exception as exc:
        print(f"{RED}Cannot start: {exc}{RESET}")
        sys.exit(1)
    print(f"Account: {target.account}  slot: {target.slot}  mode: {target.mode}\n")

    tmp = Path(tempfile.mkdtemp(prefix="iobox-live-test-"))
    results: list[Result] = []
    try:
        section_a_results, sample = section_a(target, tmp)
        results += section_a_results
        if read_only:
            results.append(Result("section-b", True, skip("--read-only")))
        else:
            results += section_b(target, tmp, sample)
        results += section_c(tmp)
        results += section_d(target, tmp)
        results += section_e(target, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{BOLD}Results{RESET}")
    for r in results:
        label = (
            f"{YELLOW}SKIP{RESET}"
            if r.skipped
            else f"{GREEN}PASS{RESET}"
            if r.passed
            else f"{RED}FAIL{RESET}"
        )
        print(f"  [{label}] {r.name}")
        if r.detail and (r.skipped or not r.passed):
            print(f"         {r.detail.splitlines()[0][:150]}")
    failed = sum(not r.passed for r in results)
    skipped = sum(r.skipped for r in results)
    passed = len(results) - failed - skipped
    print(f"\n{BOLD}{passed} passed, {failed} failed, {skipped} skipped{RESET}")
    if not read_only:
        print("Remove test messages with: python tests/live/cleanup.py")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
