"""
GmailProvider — wraps existing Gmail modules behind the EmailProvider ABC.

All Gmail API interactions are delegated to:
  - iobox.providers.google.auth      (authentication, via an injected ``GoogleAuth``)
  - iobox.providers.google._search   (search, batch metadata, sync history)
  - iobox.providers.google._retrieval (full content, batch fetch, labels, trash)
  - iobox.providers.google._sender   (compose, send, forward, drafts)

No direct Gmail API calls are made in this file.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from iobox.modes import GMAIL_SETTINGS_SCOPE
from iobox.providers.base import (
    AttachmentInfo,
    EmailData,
    EmailProvider,
    EmailQuery,
    FilterAction,
    FilterCriteria,
)
from iobox.providers.google import _filters, _retrieval, _search, _sender
from iobox.providers.google.auth import GoogleAuth

logger = logging.getLogger(__name__)


# A Gmail ``in:`` / ``-in:`` operator (``in:trash``, ``in:anywhere`` ...), but
# not words that merely end in "in" such as ``domain:``.
_IN_OPERATOR = re.compile(r"(?:^|[\s(])-?in:", re.IGNORECASE)


def _with_trash_scope(q: str, in_trash: bool) -> str:
    """Prefix ``in:trash`` when *in_trash*, unless *q* already has an ``in:`` operator."""
    if not in_trash or _IN_OPERATOR.search(q):
        return q
    return f"in:trash {q}".strip()


def _write_result(raw: dict[str, Any], status: str) -> dict[str, Any]:
    """Normalise a Gmail ``Message`` resource into the provider write-result shape.

    All ``EmailProvider`` write methods return ``{"message_id", "status"}``
    (plus ``thread_id`` when known) — see CLAUDE.md "Key Invariants".
    """
    result: dict[str, Any] = {"message_id": raw.get("id", ""), "status": status}
    if raw.get("threadId"):
        result["thread_id"] = raw["threadId"]
    return result


class GmailProvider(EmailProvider):
    """EmailProvider implementation backed by the existing Gmail modules.

    Args:
        auth: The account's ``GoogleAuth``. Construct it with a custom
            ``token_store`` to route OAuth tokens through an embedder-supplied
            backend (e.g. a Postgres-backed store for per-user storage).
    """

    #: ``get_new_messages`` accepts ``history_types`` and ``label``.
    SUPPORTS_HISTORY_FILTERS = True

    def __init__(self, auth: GoogleAuth) -> None:
        self._auth = auth
        self._service: Any | None = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def _svc(self) -> Any:
        """Return the authenticated Gmail API service, lazily authenticating."""
        if self._service is None:
            self._service = self._auth.get_service("gmail", "v1")
        return self._service

    def _build_gmail_query(self, query: EmailQuery) -> str:
        """Translate an EmailQuery into a Gmail search query string.

        When ``raw_query`` is set it is returned verbatim so callers can pass
        native Gmail search syntax directly.  Otherwise each populated field is
        converted to the equivalent Gmail operator.

        All ``EmailQuery`` fields are translated here, including date fields
        (``after`` / ``before``) which use Gmail's ``after:`` / ``before:``
        operators with ``YYYY/MM/DD`` format.  The ``search_emails`` method
        also passes dates as ``start_date`` / ``end_date`` keyword arguments
        to ``email_search.search_emails`` — the duplication is harmless and
        keeps this method a complete, self-contained translation.

        Returns:
            Gmail ``q=`` query string (may be empty string).
        """
        if query.raw_query:
            return _with_trash_scope(query.raw_query, query.in_trash)

        parts: list[str] = []

        if query.text:
            parts.append(query.text)
        if query.from_addr:
            parts.append(f"from:{query.from_addr}")
        if query.to_addr:
            parts.append(f"to:{query.to_addr}")
        if query.subject:
            parts.append(f"subject:{query.subject}")
        if query.after:
            parts.append(f"after:{query.after.strftime('%Y/%m/%d')}")
        if query.before:
            parts.append(f"before:{query.before.strftime('%Y/%m/%d')}")
        if query.has_attachment is True:
            parts.append("has:attachment")
        elif query.has_attachment is False:
            parts.append("-has:attachment")
        if query.is_unread is True:
            parts.append("is:unread")
        elif query.is_unread is False:
            parts.append("is:read")
        if query.label:
            parts.append(f"label:{query.label}")

        return _with_trash_scope(" ".join(parts), query.in_trash)

    def _to_email_data(self, raw: dict[str, Any]) -> EmailData:
        """Normalise a Gmail module result dict into an :class:`EmailData` TypedDict.

        Key differences between the raw Gmail dict and :class:`EmailData`:

        * Gmail uses ``"from"`` (a Python keyword); ``EmailData`` uses ``"from_"``.
        * Full-retrieval fields (``body``, ``content_type``, ``attachments``) may
          be absent in search/metadata results — they are only copied when present.

        Args:
            raw: Dict returned by any function in ``_search`` or ``_retrieval``.

        Returns:
            Normalised :class:`EmailData` dict.
        """
        data: EmailData = {
            "message_id": raw.get("message_id", ""),
            "subject": raw.get("subject", ""),
            "from_": raw.get("from", raw.get("from_", "")),
            "date": raw.get("date", ""),
            "snippet": raw.get("snippet", ""),
            "labels": list(raw.get("labels", [])),
            "thread_id": raw.get("thread_id", ""),
        }

        # Recipient headers — present in both search metadata and full retrieval.
        if raw.get("to"):
            data["to"] = raw["to"]
        if raw.get("cc"):
            data["cc"] = raw["cc"]
        if raw.get("bcc"):
            data["bcc"] = raw["bcc"]
        if raw.get("reply_to"):
            data["reply_to"] = raw["reply_to"]

        # Per-message fetch failure — surface it rather than returning a
        # silently blank row.
        if raw.get("error"):
            data["error"] = raw["error"]

        # Full-retrieval fields — absent in metadata-only search results.
        if "body" in raw:
            data["body"] = raw["body"]
        if "content_type" in raw:
            data["content_type"] = raw["content_type"]
        if "attachments" in raw:
            data["attachments"] = [
                AttachmentInfo(
                    id=a.get("id", ""),
                    filename=a.get("filename", ""),
                    mime_type=a.get("mime_type", "application/octet-stream"),
                    size=a.get("size", 0),
                    inline=a.get("inline", False),
                    content_id=a.get("content_id"),
                )
                for a in raw["attachments"]
            ]

        return data

    # ------------------------------------------------------------------
    # 1. Authentication & profile
    # ------------------------------------------------------------------

    def authenticate(self) -> None:
        """Trigger the OAuth flow (or load cached credentials) immediately."""
        self._service = self._auth.get_service("gmail", "v1")

    def get_profile(self) -> dict[str, Any]:
        """Return Gmail profile info (emailAddress, messagesTotal, historyId, …)."""
        profile: dict[str, Any] = self._svc.users().getProfile(userId="me").execute()
        return profile

    # ------------------------------------------------------------------
    # 2. Search & read
    # ------------------------------------------------------------------

    def search_emails(self, query: EmailQuery) -> list[EmailData]:
        """Search Gmail and return normalised metadata results.

        Date range from ``query.after`` / ``query.before`` is forwarded to
        ``_search.search_emails`` via ``start_date`` / ``end_date``.
        When no ``after`` date is given, a far-past anchor (``2000/01/01``) is
        used so that the function's default 7-day window is bypassed.
        """
        gmail_query = self._build_gmail_query(query)
        label_map = _retrieval.get_label_map(self._svc)

        # Always provide a start_date so _search doesn't fall back to the
        # 7-day default window.
        start_date = query.after.strftime("%Y/%m/%d") if query.after else "2000/01/01"
        end_date = query.before.strftime("%Y/%m/%d") if query.before else None

        results = _search.search_emails(
            self._svc,
            query=gmail_query,
            max_results=query.max_results,
            start_date=start_date,
            end_date=end_date,
            label_map=label_map,
            include_spam_trash=query.include_spam_trash,
        )
        return [self._to_email_data(r) for r in results]

    def get_email_content(
        self, message_id: str, preferred_content_type: str = "text/plain"
    ) -> EmailData:
        """Retrieve the full content of a single email."""
        label_map = _retrieval.get_label_map(self._svc)
        raw = _retrieval.get_email_content(
            self._svc,
            message_id=message_id,
            preferred_content_type=preferred_content_type,
            label_map=label_map,
        )
        return self._to_email_data(raw)

    def batch_get_emails(
        self, message_ids: list[str], preferred_content_type: str = "text/plain"
    ) -> list[EmailData]:
        """Retrieve full content for multiple emails in batched API requests."""
        label_map = _retrieval.get_label_map(self._svc)
        results = _retrieval.batch_get_emails(
            self._svc,
            message_ids=message_ids,
            preferred_content_type=preferred_content_type,
            label_map=label_map,
        )
        return [self._to_email_data(r) for r in results]

    def get_thread(self, thread_id: str) -> list[EmailData]:
        """Return all messages in a thread, ordered chronologically."""
        results = _retrieval.get_thread_content(self._svc, thread_id=thread_id)
        return [self._to_email_data(r) for r in results]

    def download_attachment(self, message_id: str, attachment_id: str) -> bytes:
        """Download a single attachment and return its raw bytes."""
        return _retrieval.download_attachment(self._svc, message_id, attachment_id)

    # ------------------------------------------------------------------
    # 3. Send, forward & drafts
    # ------------------------------------------------------------------

    def send_message(
        self,
        to: str,
        subject: str,
        body: str,
        cc: str | None = None,
        bcc: str | None = None,
        content_type: str = "plain",
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compose and immediately send an email."""
        message = _sender.compose_message(
            to=to,
            subject=subject,
            body=body,
            cc=cc,
            bcc=bcc,
            content_type=content_type,
            attachments=attachments,
        )
        return _write_result(_sender.send_message(self._svc, message), "sent")

    def forward_message(
        self, message_id: str, to: str, comment: str | None = None
    ) -> dict[str, Any]:
        """Retrieve an existing email and forward it to ``to``."""
        raw = _sender.forward_email(
            self._svc,
            message_id=message_id,
            to=to,
            additional_text=comment,
        )
        return _write_result(raw, "forwarded")

    def create_draft(
        self,
        to: str,
        subject: str,
        body: str,
        cc: str | None = None,
        bcc: str | None = None,
        content_type: str = "plain",
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compose a message and save it as a draft."""
        message = _sender.compose_message(
            to=to,
            subject=subject,
            body=body,
            cc=cc,
            bcc=bcc,
            content_type=content_type,
            attachments=attachments,
        )
        draft = _sender.create_draft(self._svc, message)
        # ``message_id`` is the *draft* id — what send_draft/delete_draft take.
        result: dict[str, Any] = {"message_id": draft.get("id", ""), "status": "draft"}
        draft_msg = draft.get("message") or {}
        if draft_msg.get("threadId"):
            result["thread_id"] = draft_msg["threadId"]
        return result

    def list_drafts(self, max_results: int = 10) -> list[dict[str, Any]]:
        """Return draft summaries: ``message_id`` (the draft ID), subject, snippet."""
        return [
            {"message_id": d["id"], **d}
            for d in _sender.list_drafts(self._svc, max_results=max_results)
        ]

    def send_draft(self, draft_id: str) -> dict[str, Any]:
        """Send an existing draft; ``message_id`` is the id of the sent message."""
        result = _write_result(_sender.send_draft(self._svc, draft_id), "sent")
        result["draft_id"] = draft_id
        return result

    def delete_draft(self, draft_id: str) -> dict[str, Any]:
        """Permanently delete a draft."""
        _sender.delete_draft(self._svc, draft_id)
        return {"message_id": draft_id, "status": "deleted"}

    # ------------------------------------------------------------------
    # 4. System operations
    # ------------------------------------------------------------------

    def mark_read(self, message_id: str, read: bool = True) -> None:
        """Mark a message as read or unread."""
        if read:
            _retrieval.modify_message_labels(self._svc, message_id, remove_labels=["UNREAD"])
        else:
            _retrieval.modify_message_labels(self._svc, message_id, add_labels=["UNREAD"])

    def set_star(self, message_id: str, starred: bool = True) -> None:
        """Add or remove the STARRED label."""
        if starred:
            _retrieval.modify_message_labels(self._svc, message_id, add_labels=["STARRED"])
        else:
            _retrieval.modify_message_labels(self._svc, message_id, remove_labels=["STARRED"])

    def archive(self, message_id: str) -> None:
        """Archive a message by removing the INBOX label."""
        _retrieval.modify_message_labels(self._svc, message_id, remove_labels=["INBOX"])

    def trash(self, message_id: str) -> None:
        """Move a message to Trash."""
        _retrieval.trash_message(self._svc, message_id)

    def untrash(self, message_id: str) -> None:
        """Restore a message from Trash."""
        _retrieval.untrash_message(self._svc, message_id)

    # ------------------------------------------------------------------
    # 5. Tag operations (Gmail labels)
    # ------------------------------------------------------------------

    def add_tag(self, message_id: str, tag_name: str) -> None:
        """Apply a label (tag) to a message, creating it if it doesn't exist.

        Resolves ``tag_name`` to a label ID; if no such label exists (including
        nested ``/``-delimited names), the label is created on the fly so that a
        new taxonomy bucket can be applied in a single call.
        """
        try:
            label_id = _retrieval.resolve_label_name(self._svc, tag_name)
        except ValueError:
            label_id = _retrieval.create_label(self._svc, tag_name)["id"]
        _retrieval.modify_message_labels(self._svc, message_id, add_labels=[label_id])

    def remove_tag(self, message_id: str, tag_name: str) -> None:
        """Remove a label (tag) from a message."""
        label_id = _retrieval.resolve_label_name(self._svc, tag_name)
        _retrieval.modify_message_labels(self._svc, message_id, remove_labels=[label_id])

    def list_tags(self) -> dict[str, str]:
        """Return the full label ID → name mapping for the authenticated account."""
        return _retrieval.get_label_map(self._svc)

    def create_tag(self, name: str) -> dict[str, str]:
        """Create a Gmail label (``/``-delimited for nesting); returns ``{id, name}``."""
        return _retrieval.create_label(self._svc, name)

    # ------------------------------------------------------------------
    # 6. Sync
    # ------------------------------------------------------------------

    def get_sync_state(self) -> str:
        """Return the current Gmail ``historyId`` as an opaque sync-state token."""
        return str(self.get_profile().get("historyId", ""))

    def _label_id(self, label: str | None) -> str | None:
        return _retrieval.resolve_label_name(self._svc, label) if label else None

    def get_new_messages(
        self,
        sync_token: str,
        *,
        history_types: list[str] | None = None,
        label: str | None = None,
    ) -> list[str] | None:
        """Return message IDs changed since ``sync_token`` (a Gmail historyId).

        By default only newly added messages are reported. Pass
        ``history_types=["labelAdded"]`` (optionally with ``"messageAdded"``) to
        also see a label added to existing mail, and ``label`` to keep only
        messages that arrived with, or gained, that label.

        Returns ``None`` when the history has expired and a full re-sync is needed.
        """
        return _search.get_new_messages(self._svc, sync_token, history_types, self._label_id(label))

    def get_new_messages_with_token(
        self,
        sync_token: str,
        *,
        history_types: list[str] | None = None,
        label: str | None = None,
    ) -> tuple[list[str], str] | None:
        """Return changed message IDs and the refreshed historyId since ``sync_token``.

        Takes the same filters as :meth:`get_new_messages`. The new token is the
        historyId the history API reported (falling back to the profile), so no
        change is missed between the two calls.

        Returns:
            A ``(message_ids, new_history_id)`` tuple, or ``None`` when the history
            has expired and a full re-sync is needed.
        """
        result = _search.get_message_changes(
            self._svc, sync_token, history_types, self._label_id(label)
        )
        if result is None:
            return None
        message_ids, latest = result
        new_token = latest or str(self.get_profile().get("historyId", ""))
        return (message_ids, str(new_token))

    # ------------------------------------------------------------------
    # 7. Filters
    # ------------------------------------------------------------------

    def _require_settings_scope(self, what: str) -> None:
        if not self._auth.has_scope(GMAIL_SETTINGS_SCOPE):
            raise _filters.scope_error(self._auth.account, what)

    def preview_filter(self, criteria: FilterCriteria, days: int = 90) -> dict[str, Any]:
        """Summarise by sender the recent mail *criteria* match (headers only)."""
        return _filters.preview_filter(self._svc, criteria, days)

    def list_filters(self) -> list[dict[str, Any]]:
        """Return the account's Gmail filters."""
        return _filters.list_filters(self._svc)

    def create_filter(
        self,
        criteria: FilterCriteria,
        action: FilterAction,
        *,
        apply_to_existing: bool = False,
        days: int = 90,
    ) -> dict[str, Any]:
        """Create a Gmail filter (or return an identical one); optionally label current matches."""
        self._require_settings_scope("creating")
        return _filters.create_filter(
            self._svc,
            self._auth.account,
            criteria,
            action,
            apply_to_existing=apply_to_existing,
            days=days,
        )

    def delete_filter(self, filter_id: str) -> dict[str, Any]:
        """Delete a Gmail filter."""
        self._require_settings_scope("deleting")
        return _filters.delete_filter(self._svc, self._auth.account, filter_id)
