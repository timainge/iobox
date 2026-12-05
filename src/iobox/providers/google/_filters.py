"""
Gmail filters (``users.settings.filters``): preview, list, create, delete.

Listing works with the read scopes. Creating and deleting need
``gmail.settings.basic`` (see :data:`iobox.modes.GMAIL_SETTINGS_SCOPE`); a
missing grant surfaces as :class:`~iobox.providers.base.MissingScopeError`.

Gmail filters only act on mail that arrives after they are created, so
:func:`create_filter` can also label current matches (``apply_to_existing``).
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from datetime import datetime, timedelta
from email.utils import parseaddr
from typing import Any

from googleapiclient.errors import HttpError

from iobox.providers.base import FilterAction, FilterCriteria, MissingScopeError
from iobox.providers.google import _retrieval
from iobox.providers.google._search import batch_get_metadata

logger = logging.getLogger(__name__)

#: Most messages ``preview_filter`` reads metadata for.
PREVIEW_LIMIT = 500
#: Most messages ``apply_to_existing`` labels in one call.
BACKFILL_LIMIT = 5000
#: Sample subjects shown per sender in a preview.
SAMPLES_PER_SENDER = 3


# ── Criteria / action ↔ Gmail API ─────────────────────────────────────────────


def _group(value: str) -> str:
    """Wrap a multi-term value in parentheses for a search operator."""
    value = value.strip()
    return f"({value})" if any(c.isspace() for c in value) else value


def criteria_to_query(criteria: FilterCriteria) -> str:
    """The Gmail search query matching what a filter with *criteria* would."""
    parts: list[str] = []
    if criteria.from_addr:
        parts.append(f"from:{_group(criteria.from_addr)}")
    if criteria.to_addr:
        parts.append(f"to:{_group(criteria.to_addr)}")
    if criteria.subject:
        parts.append(f"subject:{_group(criteria.subject)}")
    if criteria.query:
        parts.append(_group(criteria.query))
    if criteria.has_attachment:
        parts.append("has:attachment")
    return " ".join(parts)


def criteria_to_api(criteria: FilterCriteria) -> dict[str, Any]:
    """A ``Filter.criteria`` body."""
    body: dict[str, Any] = {}
    if criteria.from_addr:
        body["from"] = criteria.from_addr.strip()
    if criteria.to_addr:
        body["to"] = criteria.to_addr.strip()
    if criteria.subject:
        body["subject"] = criteria.subject.strip()
    if criteria.query:
        body["query"] = criteria.query.strip()
    if criteria.has_attachment:
        body["hasAttachment"] = True
    return body


def action_to_api(action: FilterAction, label_id: str | None) -> dict[str, Any]:
    """A ``Filter.action`` body (*label_id* is the resolved ``add_label``)."""
    remove: list[str] = []
    if action.remove_inbox:
        remove.append("INBOX")
    if action.mark_read:
        remove.append("UNREAD")
    if action.never_spam:
        remove.append("SPAM")
    body: dict[str, Any] = {}
    if label_id:
        body["addLabelIds"] = [label_id]
    if remove:
        body["removeLabelIds"] = remove
    return body


def _api_to_dict(raw: dict[str, Any], label_map: dict[str, str]) -> dict[str, Any]:
    """A Gmail ``Filter`` as iobox reports it: label IDs resolved to names."""
    criteria = dict(raw.get("criteria") or {})
    api_action = raw.get("action") or {}
    action: dict[str, Any] = {}
    add = [label_map.get(lid, lid) for lid in api_action.get("addLabelIds", [])]
    if add:
        action["add_labels"] = add
    removed = set(api_action.get("removeLabelIds", []))
    if "INBOX" in removed:
        action["remove_inbox"] = True
    if "UNREAD" in removed:
        action["mark_read"] = True
    if "SPAM" in removed:
        action["never_spam"] = True
    other = sorted(removed - {"INBOX", "UNREAD", "SPAM"})
    if other:
        action["remove_labels"] = [label_map.get(lid, lid) for lid in other]
    if api_action.get("forward"):
        action["forward"] = api_action["forward"]
    return {"id": raw.get("id", ""), "criteria": criteria, "action": action}


def _normalise(body: dict[str, Any]) -> dict[str, Any]:
    """Compare filter bodies independent of list order and string padding."""
    out: dict[str, Any] = {}
    for key, value in body.items():
        if isinstance(value, list):
            out[key] = sorted(value)
        elif isinstance(value, str):
            out[key] = value.strip()
        elif value not in (None, False, ""):
            out[key] = value
    return out


def scope_error(account: str, what: str) -> MissingScopeError:
    return MissingScopeError(
        f"Re-consent needed for filters: {what} Gmail filters needs the "
        f"gmail.settings.basic permission, which the saved sign-in for {account} "
        f"doesn't have. Run `iobox space login {account}` (it keeps the permissions "
        "already granted)."
    )


def _is_scope_failure(error: HttpError) -> bool:
    status = getattr(getattr(error, "resp", None), "status", None)
    text = str(error).lower()
    return status == 403 and ("insufficient" in text or "scope" in text or "permission" in text)


# ── Operations ────────────────────────────────────────────────────────────────


def list_filters(service: Any) -> list[dict[str, Any]]:
    """Every filter on the account, with label IDs resolved to names."""
    result = service.users().settings().filters().list(userId="me").execute()
    raw_filters = result.get("filter", [])
    label_map = _retrieval.get_label_map(service) if raw_filters else {}
    return [_api_to_dict(f, label_map) for f in raw_filters]


def _search_ids(service: Any, query: str, limit: int) -> tuple[list[str], bool]:
    """Message IDs matching *query* (newest first, excluding spam/trash), and whether
    more than *limit* matched."""
    ids: list[str] = []
    page_token: str | None = None
    while True:
        kwargs: dict[str, Any] = {
            "userId": "me",
            "q": query,
            "maxResults": min(500, limit + 1 - len(ids)),
        }
        if page_token:
            kwargs["pageToken"] = page_token
        result = service.users().messages().list(**kwargs).execute()
        ids.extend(m["id"] for m in result.get("messages", []))
        page_token = result.get("nextPageToken")
        if len(ids) > limit:
            return ids[:limit], True
        if not page_token:
            return ids, False


def _windowed(query: str, days: int) -> str:
    if days < 1:
        raise ValueError("days must be at least 1.")
    after = (datetime.now() - timedelta(days=days)).strftime("%Y/%m/%d")
    return f"{query} after:{after}".strip()


def _check_criteria(criteria: FilterCriteria) -> None:
    if criteria.is_empty():
        raise ValueError("A filter needs at least one criterion (from, to, subject, query, ...).")


def preview_filter(
    service: Any, criteria: FilterCriteria, days: int = 90, limit: int = PREVIEW_LIMIT
) -> dict[str, Any]:
    """Summarise, by sender, the mail from the last *days* days that *criteria* match.

    Reads headers only (``format=metadata``): sender, subject and date. No
    bodies or snippets are returned.
    """
    _check_criteria(criteria)
    query = criteria_to_query(criteria)
    ids, truncated = _search_ids(service, _windowed(query, days), limit)
    senders: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for meta in batch_get_metadata(service, ids) if ids else []:
        if meta.get("error"):
            continue
        name, addr = parseaddr(meta.get("from", ""))
        key = (addr or meta.get("from", "") or "unknown").lower()
        entry = senders.setdefault(key, {"sender": key, "names": [], "count": 0, "samples": []})
        entry["count"] += 1
        if name and name not in entry["names"]:
            entry["names"].append(name)
        if len(entry["samples"]) < SAMPLES_PER_SENDER:
            entry["samples"].append(
                {"subject": meta.get("subject", ""), "date": meta.get("date", "")}
            )
    ranked = sorted(senders.values(), key=lambda e: (-e["count"], e["sender"]))
    return {
        "query": query,
        "days": days,
        "total": len(ids),
        "truncated": truncated,
        "senders": ranked,
    }


def create_filter(
    service: Any,
    account: str,
    criteria: FilterCriteria,
    action: FilterAction,
    *,
    apply_to_existing: bool = False,
    days: int = 90,
) -> dict[str, Any]:
    """Create a Gmail filter, or return an identical existing one.

    With *apply_to_existing*, also adds the filter's label to matching mail
    from the last *days* days (Gmail filters only act on new mail). Only the
    label is applied to existing mail; inbox/read/spam actions are not.
    """
    _check_criteria(criteria)
    if action.is_empty():
        raise ValueError(
            "A filter needs at least one action (add_label, remove_inbox, mark_read, never_spam)."
        )
    if apply_to_existing and not action.add_label:
        raise ValueError("apply_to_existing needs add_label: it labels the current matches.")

    label_id: str | None = None
    if action.add_label:
        try:
            label_id = _retrieval.resolve_label_name(service, action.add_label)
        except ValueError:
            label_id = _retrieval.create_label(service, action.add_label)["id"]

    body = {"criteria": criteria_to_api(criteria), "action": action_to_api(action, label_id)}
    existing = service.users().settings().filters().list(userId="me").execute().get("filter", [])
    match = next(
        (
            f
            for f in existing
            if _normalise(f.get("criteria") or {}) == _normalise(body["criteria"])
            and _normalise(f.get("action") or {}) == _normalise(body["action"])
        ),
        None,
    )
    if match is not None:
        raw, status = match, "exists"
    else:
        try:
            raw = service.users().settings().filters().create(userId="me", body=body).execute()
        except HttpError as error:
            if _is_scope_failure(error):
                raise scope_error(account, "creating") from error
            raise
        status = "created"

    result = _api_to_dict(raw, _retrieval.get_label_map(service))
    result["status"] = status
    if apply_to_existing and label_id:
        ids, truncated = _search_ids(
            service, _windowed(criteria_to_query(criteria), days), BACKFILL_LIMIT
        )
        if ids:
            _retrieval.batch_modify_labels(service, ids, add_labels=[label_id])
        result["applied_count"] = len(ids)
        result["applied_days"] = days
        if truncated:
            result["applied_truncated"] = True
    return result


def delete_filter(service: Any, account: str, filter_id: str) -> dict[str, Any]:
    """Delete a filter by ID."""
    try:
        service.users().settings().filters().delete(userId="me", id=filter_id).execute()
    except HttpError as error:
        if _is_scope_failure(error):
            raise scope_error(account, "deleting") from error
        status = getattr(getattr(error, "resp", None), "status", None)
        if status == 404:
            raise KeyError(f"No filter with ID {filter_id!r}.") from error
        raise
    return {"id": filter_id, "status": "deleted"}
