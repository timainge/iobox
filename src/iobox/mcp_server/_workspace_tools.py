"""MCP workspace tools: cross-type and semantic search, discovery, auth status."""

from pathlib import Path
from typing import Any

from iobox.mcp_server import _core
from iobox.mcp_server._core import ToolInputError, _tool, _with_slot_errors
from iobox.modes import MCP_TOOLS_BY_MODE, get_mode_from_env

_TYPES = ("email", "event", "file")


@_tool
def search_workspace(
    query: str,
    types: list[str] | None = None,
    max_results: int = 10,
    workspace: str | None = None,
) -> list[dict]:
    """Search email, calendar events and files across every account at once.

    Each result has ``resource_type`` and ``slot`` (the account it came from):
    pass ``slot`` as ``provider`` to fetch, save or change that item. Slots that
    fail are reported as trailing ``{"slot", "error"}`` entries.

    Args:
        query: Search text.
        types: Any of ``"email"``, ``"event"``, ``"file"`` (default: all).
        max_results: Maximum results per type (default 10).
        workspace: Optional workspace name (default: active workspace).
    """
    unknown = sorted(set(types or []) - set(_TYPES))
    if unknown:
        raise ToolInputError(f"Unknown types {unknown}; use email, event, file.")
    ws = _core._get_workspace(workspace)
    results = ws.search(query, types=types, max_results_per_type=max_results)
    return _with_slot_errors(ws, [dict(r) for r in results])


@_tool
def semantic_search_workspace(
    query: str,
    types: list[str] | None = None,
    top_k: int = 10,
    backend: str = "openai",
    workspace: str | None = None,
) -> list[dict]:
    """Semantic (vector) search across indexed workspace resources.

    Requires ``pip install 'iobox[semantic]'`` and an index. Nothing in iobox
    builds the index yet, so an unindexed workspace returns a single
    ``{"error": "No semantic index ..."}`` entry; use ``search_workspace`` for
    keyword search.

    Args:
        query: Natural-language query.
        types: Any of ``"email"``, ``"event"``, ``"file"`` (default: all).
        top_k: Maximum results (default 10).
        backend: ``"openai"`` (default), ``"voyage"`` or ``"local"``.
        workspace: Workspace name (default: active workspace).

    Returns:
        ``{id, resource_type, provider_id, score}`` dicts, best first.
    """
    try:
        from iobox.processing.embed import get_backend, semantic_search
    except ImportError:
        raise ToolInputError(
            "Semantic search requires 'iobox[semantic]'. Run: pip install 'iobox[semantic]'"
        ) from None
    import iobox.space_config as sc

    ws_name = workspace or sc.get_active_space()
    if not ws_name:
        raise ToolInputError("No active workspace. Set one with `iobox space use NAME`.")
    if ws_name not in sc.list_spaces():
        raise ToolInputError(f"Workspace '{ws_name}' not found.")
    # Check the index read-only first: avoids an embedding API call and
    # creating an empty index as a side effect.
    if _indexed_count(sc.INDEXES_DIR / ws_name / "index.db", ws_name) == 0:
        raise ToolInputError(
            f"No semantic index for workspace {ws_name}; nothing has been indexed yet. "
            "Use search_workspace for keyword search."
        )
    return semantic_search(  # type: ignore[no-any-return]
        query,
        ws_name,
        types=types,
        top_k=top_k,
        backend=get_backend(backend),
        credentials_dir=str(sc.IOBOX_HOME),
    )


def _indexed_count(db_path: Path, ws_name: str) -> int:
    """Count indexed resources for *ws_name* without creating anything on disk."""
    import sqlite3

    if not db_path.is_file():
        return 0
    try:
        conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM resource_embeddings WHERE workspace = ?", (ws_name,)
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row else 0


@_tool
def list_workspaces() -> dict:
    """List the configured workspaces and the active one.

    Returns:
        ``workspaces`` (names) and ``active`` (name or None).
    """
    import iobox.space_config as sc

    return {"workspaces": sc.list_spaces(), "active": sc.get_active_space()}


@_tool
def set_active_workspace(name: str) -> dict:
    """Make ``name`` the active workspace.

    Returns:
        ``active`` set to the new name.
    """
    import iobox.space_config as sc

    available = sc.list_spaces()
    if name not in available:
        raise ToolInputError(
            f"Workspace '{name}' not found. Available: {', '.join(available) or '(none)'}"
        )
    sc.set_active_space(name)
    return {"active": name}


@_tool
def list_provider_slots(workspace: str | None = None) -> dict:
    """List every account (slot) in a workspace, by kind.

    Use the ``name`` values as ``provider`` in other tools. ``mode`` is what
    iobox may do with that account (readonly, standard or dangerous).

    Returns:
        ``email``, ``calendar`` and ``file`` lists of
        ``{name, mode, provider_class}``.
    """
    ws = _core._get_workspace(workspace)

    def describe(slot: Any) -> dict:
        return {
            "name": slot.name,
            "mode": slot.mode,
            "provider_class": type(slot.provider).__name__,
        }

    return {
        "workspace": ws.name,
        "email": [describe(s) for s in ws.email_providers],
        "calendar": [describe(s) for s in ws.calendar_providers],
        "file": [describe(s) for s in ws.file_providers],
    }


# ── Auth ──────────────────────────────────────────────────────────────────────

_WRITE_OP_TOOLS = ("create_draft", "modify_labels", "create_event", "upload_file")
_SEND_OP_TOOLS = ("send_email", "send_draft", "forward_email", "trash_email")


def _mode_capabilities() -> dict[str, Any]:
    """Describe the server's mode, derived from the allowlist that registers tools."""
    mode = get_mode_from_env()
    allowed = MCP_TOOLS_BY_MODE[mode]
    caps: dict[str, Any] = {
        "mode": mode.value,
        "available_write_ops": all(t in allowed for t in _WRITE_OP_TOOLS),
        "available_send_ops": all(t in allowed for t in _SEND_OP_TOOLS),
    }
    if not caps["available_send_ops"]:
        caps["mode_hint"] = (
            f"Running in {mode.value} mode. "
            + (
                "Set IOBOX_MODE=standard for labels/drafts/calendar/file writes, or "
                if not caps["available_write_ops"]
                else ""
            )
            + "set IOBOX_MODE=dangerous to send mail (including drafts), forward, or delete."
        )
    return caps


@_tool
def auth_status(workspace: str | None = None, live: bool = False) -> dict:
    """Report sign-in state for each account in a workspace, and the server's mode.

    By default this only checks for saved tokens on disk: it never contacts
    Google or Microsoft. With ``live=True`` it also calls each signed-in slot to
    confirm the token works and which account it belongs to. It never starts a
    sign-in; run ``iobox space login`` in a terminal for that.

    ``mode`` / ``available_write_ops`` / ``available_send_ops`` explain missing
    tools: they depend on the server's ``IOBOX_MODE``. Each account's own
    ``mode`` limits what may be done with it.

    Args:
        workspace: Optional workspace name (default: active workspace).
        live: Also check each signed-in slot against its provider (default False).

    Returns:
        ``workspace``, ``authenticated`` (every account signed in), ``services``
        (``{service, account, slot, mode, scopes, authenticated}``), the mode
        fields above and, with ``live``, ``slots`` (slot → ``{authenticated,
        account, error}``).
    """
    import iobox.space_config as sc

    caps = _mode_capabilities()
    ws = _core._get_workspace(workspace)
    config = sc.load_space(ws.name)
    signed_in = {entry.id: sc.is_authenticated(entry) for entry in config.services}
    services = [
        {
            "service": e.service,
            "account": e.account,
            "slot": e.slug,
            "mode": e.mode,
            "scopes": list(e.scopes),
            "authenticated": signed_in[e.id],
        }
        for e in config.services
    ]
    out: dict[str, Any] = {
        "workspace": ws.name,
        "authenticated": bool(services) and all(s["authenticated"] for s in services),
        "services": services,
        **caps,
    }
    if live:
        out["slots"] = {
            slot.name: _live_check(slot, signed_in.get(slot.service_id or ""))
            for slot in ws.email_providers + ws.calendar_providers + ws.file_providers
        }
    return out


def _live_check(slot: Any, has_token: bool | None) -> dict[str, Any]:
    if has_token is False:
        return {
            "authenticated": False,
            "account": None,
            "error": "Not signed in; run `iobox space login` in a terminal.",
        }
    try:
        profile = slot.provider.get_profile()
    except Exception as exc:
        return {"authenticated": False, "account": None, "error": str(exc)}
    return {
        "authenticated": True,
        "account": profile.get("emailAddress") or profile.get("email") or "",
        "error": None,
    }
