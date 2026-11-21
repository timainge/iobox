"""MCP server core: the FastMCP instance, tool registry, workspace/slot resolution."""

from __future__ import annotations

import functools
import typing
from datetime import date
from typing import Any

from mcp.server.fastmcp import FastMCP

from iobox.modes import MCP_TOOLS_BY_MODE, AccessMode, required_mode
from iobox.providers.base import EmailQuery
from iobox.utils import parse_date_range
from iobox.workspace import ProviderSlot, Workspace, WorkspaceError, load_workspace

mcp = FastMCP("iobox")

# Tool functions are collected here and registered with ``mcp.tool()`` only if
# the server's access mode allows them (see ``register_tools``).
_ALL_TOOLS: dict[str, Any] = {}


class ToolInputError(Exception):
    """A tool call that must be refused with ``{"error": ...}`` rather than raised."""


def _error_result(fn: Any, message: str) -> Any:
    """Return ``{"error": message}`` in the shape *fn* normally returns."""
    ret = getattr(fn, "__annotations__", {}).get("return")
    if isinstance(ret, str):
        ret = ret.split("|")[0].strip()
        return [{"error": message}] if ret.startswith("list") else {"error": message}
    if ret is list or typing.get_origin(ret) is list:
        return [{"error": message}]
    return {"error": message}


def _tool(fn: Any) -> Any:
    """Collect a tool function; any exception it raises becomes ``{"error": ...}``.

    A tool never surfaces an unhandled exception to the MCP client: refused
    input (``ToolInputError``), workspace/slot problems and provider failures
    all come back as an error result in the tool's normal return shape.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            return _error_result(fn, str(exc) or type(exc).__name__)

    _ALL_TOOLS[fn.__name__] = wrapper
    return wrapper


def register_tools(mode: AccessMode) -> None:
    """Register only the MCP tools allowed for *mode*."""
    allowed = MCP_TOOLS_BY_MODE[mode]
    for name, fn in _ALL_TOOLS.items():
        if name in allowed:
            mcp.tool()(fn)


# ── Workspace and slot resolution ─────────────────────────────────────────────


def _get_workspace(name: str | None = None) -> Workspace:
    """Load the named (or active) workspace; a missing/broken one is a tool error."""
    try:
        return load_workspace(name)
    except WorkspaceError as exc:
        raise ToolInputError(str(exc)) from exc


def _check_mode(slot: ProviderSlot, tool: str) -> None:
    """Refuse unless *slot*'s account mode allows *tool*."""
    needed = required_mode(tool, MCP_TOOLS_BY_MODE)
    if needed is None:
        return
    try:
        slot.require_mode(needed.value, tool)
    except WorkspaceError as exc:
        raise ToolInputError(str(exc)) from exc


def _resolve_slot(
    kind: str, provider: str | None, workspace: str | None, tool: str
) -> ProviderSlot:
    """Resolve the one slot a single-item *tool* acts on and check its mode.

    Without *provider* this is the workspace's only slot of *kind*; with
    several it is an error naming them (pass a result's ``slot`` as
    ``provider``).
    """
    ws = _get_workspace(workspace)
    try:
        slot = ws.slot(kind, provider)
    except WorkspaceError as exc:
        raise ToolInputError(str(exc)) from exc
    _check_mode(slot, tool)
    return slot


def _resolve_email_provider(provider: str | None, workspace: str | None, tool: str) -> Any:
    """The email provider a single-message *tool* acts on (see ``_resolve_slot``)."""
    return _resolve_slot("email", provider, workspace, tool).provider


def _fan_out_filter(ws: Workspace, kind: str, provider: str | None) -> list[str] | None:
    """Validate an optional slot name for a fan-out; return the ``providers`` filter."""
    try:
        ws.check_slot_name(kind, provider)
    except WorkspaceError as exc:
        raise ToolInputError(str(exc)) from exc
    if not ws.slots(kind):
        raise ToolInputError(f"Workspace '{ws.name}' has no {kind} accounts configured.")
    return [provider] if provider else None


def _with_slot_errors(ws: Workspace, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Append one ``{"slot", "error"}`` entry per slot that failed during fan-out.

    Fan-out never raises on a per-slot failure, so without this a revoked
    token on one account would look like "no results" for that account.
    """
    for slot, err in sorted(ws.last_errors.items()):
        results.append({"slot": slot, "error": f"Slot '{slot}' failed: {err}"})
    return results


# ── Email queries ─────────────────────────────────────────────────────────────


def _date_window(
    days: int | None, start_date: str | None, end_date: str | None
) -> tuple[date | None, date | None]:
    """``(after, before)`` from tool date params; ``end_date`` is inclusive."""
    try:
        return parse_date_range(days or None, start_date, end_date)
    except (ValueError, TypeError) as exc:
        raise ToolInputError(f"Invalid date: {exc}") from None


def _email_query(
    query: str,
    max_results: int,
    days: int | None,
    start_date: str | None,
    end_date: str | None,
    include_spam_trash: bool = False,
) -> EmailQuery:
    after, before = _date_window(days, start_date, end_date)
    return EmailQuery(
        text=query,
        max_results=max_results,
        after=after,
        before=before,
        include_spam_trash=include_spam_trash,
    )


BATCH_MAX_RESULTS = 100


def _batch_query(
    query: str,
    max_results: int,
    days: int,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[EmailQuery, str | None]:
    """Build a bounded query for a destructive batch tool.

    Requires a non-empty query, and ``days >= 1`` unless ``start_date`` gives
    an explicit lower bound. Clamps ``max_results`` to 1..``BATCH_MAX_RESULTS``.
    Returns ``(query, note)`` where *note* explains any clamping.
    """
    if not query or not query.strip():
        raise ToolInputError(
            "Batch operations require a non-empty query; refusing to act on the whole mailbox."
        )
    if not start_date and (days is None or days < 1):
        raise ToolInputError(
            "Batch operations require days >= 1 (or an explicit start_date); "
            "refusing to act on the whole mailbox history."
        )
    limit = max(1, min(int(max_results), BATCH_MAX_RESULTS))
    eq = _email_query(query, limit, days, start_date, end_date)
    note = f"max_results clamped to {limit}." if limit != max_results else None
    return eq, note


def _batch_result(
    count_key: str,
    matched: int,
    succeeded: list[str],
    failed: list[dict[str, str]],
    note: str | None,
) -> dict[str, Any]:
    """Summarise a batch: ``<count_key>`` (successes), matched, per-item outcome."""
    result: dict[str, Any] = {
        count_key: len(succeeded),
        "matched_count": matched,
        "succeeded": succeeded,
        "failed": failed,
    }
    if note:
        result["detail"] = note
    return result
