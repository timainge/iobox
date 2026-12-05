"""Unit tests for Gmail filters: ``providers.google._filters`` and the GmailProvider methods."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httplib2
import pytest
from googleapiclient.errors import HttpError

from iobox.modes import GMAIL_SETTINGS_SCOPE
from iobox.providers.base import FilterAction, FilterCriteria, MissingScopeError
from iobox.providers.google import _filters
from iobox.providers.google.email import GmailProvider

RETRIEVAL = "iobox.providers.google._filters._retrieval"


def _http_error(status: int, body: bytes = b"") -> HttpError:
    return HttpError(httplib2.Response({"status": status}), body)


def _service(existing: list[dict] | None = None, ids: list[str] | None = None) -> MagicMock:
    """A mock Gmail service: *existing* filters, *ids* matching any search."""
    svc = MagicMock(name="gmail")
    filters = svc.users.return_value.settings.return_value.filters.return_value
    filters.list.return_value.execute.return_value = {"filter": existing or []}
    filters.create.return_value.execute.side_effect = lambda: {
        "id": "new-filter",
        **filters.create.call_args.kwargs["body"],
    }
    messages = svc.users.return_value.messages.return_value
    messages.list.return_value.execute.return_value = {"messages": [{"id": i} for i in (ids or [])]}
    return svc


def _filters_api(svc: MagicMock) -> MagicMock:
    return svc.users.return_value.settings.return_value.filters.return_value


@pytest.fixture
def labels():
    """Label lookups: ``gn/ingest`` exists as Label_1; anything else is missing."""
    with (
        patch(f"{RETRIEVAL}.resolve_label_name") as resolve,
        patch(f"{RETRIEVAL}.create_label") as create,
        patch(f"{RETRIEVAL}.get_label_map") as label_map,
        patch(f"{RETRIEVAL}.batch_modify_labels") as batch,
    ):

        def _resolve(_svc, name):
            if name == "gn/ingest":
                return "Label_1"
            raise ValueError(f"Label '{name}' not found")

        resolve.side_effect = _resolve
        create.side_effect = lambda _svc, name: {"id": "Label_new", "name": name}
        label_map.return_value = {"Label_1": "gn/ingest", "Label_new": "new/label"}
        yield {"resolve": resolve, "create": create, "batch": batch}


class TestTranslation:
    def test_query_groups_multi_term_values(self):
        c = FilterCriteria(
            from_addr="a@x.com OR @y.org", subject="weekly digest", has_attachment=True
        )
        assert _filters.criteria_to_query(c) == (
            "from:(a@x.com OR @y.org) subject:(weekly digest) has:attachment"
        )

    def test_single_term_values_are_not_grouped(self):
        c = FilterCriteria(from_addr="@public.digital", query="list:news.example.com")
        assert _filters.criteria_to_query(c) == "from:@public.digital list:news.example.com"

    def test_criteria_body(self):
        c = FilterCriteria(from_addr=" a@x.com ", to_addr="me@x.com", has_attachment=True)
        assert _filters.criteria_to_api(c) == {
            "from": "a@x.com",
            "to": "me@x.com",
            "hasAttachment": True,
        }

    def test_action_body(self):
        a = FilterAction(add_label="x", remove_inbox=True, mark_read=True, never_spam=True)
        assert _filters.action_to_api(a, "Label_1") == {
            "addLabelIds": ["Label_1"],
            "removeLabelIds": ["INBOX", "UNREAD", "SPAM"],
        }

    def test_list_resolves_label_names(self, labels):
        svc = _service(
            existing=[
                {
                    "id": "f1",
                    "criteria": {"from": "a@x.com"},
                    "action": {"addLabelIds": ["Label_1"], "removeLabelIds": ["INBOX"]},
                }
            ]
        )
        assert _filters.list_filters(svc) == [
            {
                "id": "f1",
                "criteria": {"from": "a@x.com"},
                "action": {"add_labels": ["gn/ingest"], "remove_inbox": True},
            }
        ]


class TestPreview:
    def test_groups_by_sender_with_samples_and_no_bodies(self):
        svc = _service(ids=["m1", "m2", "m3"])
        meta = [
            {
                "message_id": "m1",
                "from": "Public Digital <news@public.digital>",
                "subject": "Issue 1",
                "date": "Mon, 1 Dec 2026 09:00:00 +0000",
                "snippet": "PRIVATE SNIPPET",
            },
            {
                "message_id": "m2",
                "from": "news@public.digital",
                "subject": "Issue 2",
                "date": "Mon, 24 Nov 2026 09:00:00 +0000",
                "snippet": "PRIVATE SNIPPET",
            },
            {
                "message_id": "m3",
                "from": "Other <o@public.digital>",
                "subject": "Hi",
                "date": "",
                "snippet": "",
            },
        ]
        with patch("iobox.providers.google._filters.batch_get_metadata", return_value=meta):
            result = _filters.preview_filter(svc, FilterCriteria(from_addr="@public.digital"))
        assert result["total"] == 3 and result["truncated"] is False
        assert result["query"] == "from:@public.digital"
        top = result["senders"][0]
        assert top["sender"] == "news@public.digital"
        assert top["count"] == 2
        assert top["names"] == ["Public Digital"]
        assert [s["subject"] for s in top["samples"]] == ["Issue 1", "Issue 2"]
        assert "PRIVATE SNIPPET" not in repr(result)
        q = svc.users.return_value.messages.return_value.list.call_args.kwargs["q"]
        assert q.startswith("from:@public.digital after:")

    def test_truncates_at_limit(self):
        svc = _service(ids=[f"m{i}" for i in range(5)])
        with patch("iobox.providers.google._filters.batch_get_metadata", return_value=[]):
            result = _filters.preview_filter(svc, FilterCriteria(query="x"), limit=3)
        assert result["total"] == 3 and result["truncated"] is True

    def test_needs_a_criterion(self):
        with pytest.raises(ValueError, match="at least one criterion"):
            _filters.preview_filter(MagicMock(), FilterCriteria())

    def test_days_must_be_positive(self):
        with pytest.raises(ValueError, match="days"):
            _filters.preview_filter(MagicMock(), FilterCriteria(query="x"), days=0)


class TestCreate:
    def test_creates_with_existing_label(self, labels):
        svc = _service()
        result = _filters.create_filter(
            svc, "a@x.com", FilterCriteria(from_addr="@x.org"), FilterAction(add_label="gn/ingest")
        )
        body = _filters_api(svc).create.call_args.kwargs["body"]
        assert body == {"criteria": {"from": "@x.org"}, "action": {"addLabelIds": ["Label_1"]}}
        assert result["status"] == "created"
        assert result["id"] == "new-filter"
        assert result["action"] == {"add_labels": ["gn/ingest"]}
        labels["create"].assert_not_called()

    def test_creates_missing_label(self, labels):
        svc = _service()
        _filters.create_filter(
            svc, "a", FilterCriteria(from_addr="@x.org"), FilterAction(add_label="new/label")
        )
        labels["create"].assert_called_once_with(svc, "new/label")
        body = _filters_api(svc).create.call_args.kwargs["body"]
        assert body["action"] == {"addLabelIds": ["Label_new"]}

    def test_identical_filter_is_returned_not_duplicated(self, labels):
        existing = {
            "id": "f-old",
            "criteria": {"from": "@x.org"},
            "action": {"addLabelIds": ["Label_1"], "removeLabelIds": ["UNREAD", "INBOX"]},
        }
        svc = _service(existing=[existing])
        result = _filters.create_filter(
            svc,
            "a",
            FilterCriteria(from_addr=" @x.org"),
            FilterAction(add_label="gn/ingest", remove_inbox=True, mark_read=True),
        )
        _filters_api(svc).create.assert_not_called()
        assert result["status"] == "exists" and result["id"] == "f-old"

    def test_different_action_is_a_new_filter(self, labels):
        existing = {
            "id": "f-old",
            "criteria": {"from": "@x.org"},
            "action": {"addLabelIds": ["Label_1"]},
        }
        svc = _service(existing=[existing])
        result = _filters.create_filter(
            svc,
            "a",
            FilterCriteria(from_addr="@x.org"),
            FilterAction(add_label="gn/ingest", remove_inbox=True),
        )
        assert result["status"] == "created"

    def test_apply_to_existing_labels_matches_and_counts(self, labels):
        svc = _service(ids=["m1", "m2"])
        result = _filters.create_filter(
            svc,
            "a",
            FilterCriteria(from_addr="@x.org"),
            FilterAction(add_label="gn/ingest", remove_inbox=True),
            apply_to_existing=True,
            days=30,
        )
        labels["batch"].assert_called_once_with(svc, ["m1", "m2"], add_labels=["Label_1"])
        assert result["applied_count"] == 2 and result["applied_days"] == 30
        q = svc.users.return_value.messages.return_value.list.call_args.kwargs["q"]
        assert q.startswith("from:@x.org after:")

    def test_apply_to_existing_with_no_matches(self, labels):
        svc = _service(ids=[])
        result = _filters.create_filter(
            svc,
            "a",
            FilterCriteria(from_addr="@x.org"),
            FilterAction(add_label="gn/ingest"),
            apply_to_existing=True,
        )
        labels["batch"].assert_not_called()
        assert result["applied_count"] == 0

    def test_apply_to_existing_needs_a_label(self):
        with pytest.raises(ValueError, match="add_label"):
            _filters.create_filter(
                MagicMock(),
                "a",
                FilterCriteria(from_addr="@x.org"),
                FilterAction(remove_inbox=True),
                apply_to_existing=True,
            )

    def test_needs_an_action(self):
        with pytest.raises(ValueError, match="at least one action"):
            _filters.create_filter(MagicMock(), "a", FilterCriteria(from_addr="x"), FilterAction())

    def test_insufficient_scope_is_a_reconsent_error(self, labels):
        svc = _service()
        _filters_api(svc).create.return_value.execute.side_effect = _http_error(
            403, b'{"error": {"message": "Request had insufficient authentication scopes."}}'
        )
        with pytest.raises(MissingScopeError, match="Re-consent needed for filters") as exc:
            _filters.create_filter(
                svc, "a@x.com", FilterCriteria(from_addr="y"), FilterAction(mark_read=True)
            )
        assert "iobox space login a@x.com" in str(exc.value)

    def test_other_http_errors_propagate(self, labels):
        svc = _service()
        _filters_api(svc).create.return_value.execute.side_effect = _http_error(400, b"bad")
        with pytest.raises(HttpError):
            _filters.create_filter(
                svc, "a", FilterCriteria(from_addr="y"), FilterAction(mark_read=True)
            )


class TestDelete:
    def test_delete(self):
        svc = _service()
        assert _filters.delete_filter(svc, "a", "f1") == {"id": "f1", "status": "deleted"}
        _filters_api(svc).delete.assert_called_once_with(userId="me", id="f1")

    def test_unknown_filter(self):
        svc = _service()
        _filters_api(svc).delete.return_value.execute.side_effect = _http_error(404)
        with pytest.raises(KeyError, match="f1"):
            _filters.delete_filter(svc, "a", "f1")

    def test_insufficient_scope(self):
        svc = _service()
        _filters_api(svc).delete.return_value.execute.side_effect = _http_error(
            403, b"insufficientPermissions"
        )
        with pytest.raises(MissingScopeError):
            _filters.delete_filter(svc, "a", "f1")


class TestGmailProviderFilters:
    @pytest.fixture
    def provider(self):
        auth = MagicMock(account="a@x.com")
        auth.has_scope.return_value = True
        p = GmailProvider(auth=auth)
        p._service = MagicMock(name="gmail")
        return p

    def test_create_without_settings_scope_fails_before_any_call(self, provider):
        provider._auth.has_scope.return_value = False
        with (
            patch("iobox.providers.google._filters.create_filter") as create,
            pytest.raises(MissingScopeError, match="iobox space login a@x.com"),
        ):
            provider.create_filter(FilterCriteria(from_addr="x"), FilterAction(mark_read=True))
        create.assert_not_called()
        provider._auth.has_scope.assert_called_once_with(GMAIL_SETTINGS_SCOPE)

    def test_delete_without_settings_scope(self, provider):
        provider._auth.has_scope.return_value = False
        with pytest.raises(MissingScopeError):
            provider.delete_filter("f1")

    def test_create_delegates(self, provider):
        criteria, action = FilterCriteria(from_addr="x"), FilterAction(add_label="L")
        with patch("iobox.providers.google._filters.create_filter") as create:
            provider.create_filter(criteria, action, apply_to_existing=True, days=7)
        create.assert_called_once_with(
            provider._service, "a@x.com", criteria, action, apply_to_existing=True, days=7
        )

    def test_preview_and_list_need_no_settings_scope(self, provider):
        provider._auth.has_scope.return_value = False
        with (
            patch("iobox.providers.google._filters.preview_filter") as preview,
            patch("iobox.providers.google._filters.list_filters") as listing,
        ):
            provider.preview_filter(FilterCriteria(from_addr="x"), days=30)
            provider.list_filters()
        preview.assert_called_once()
        listing.assert_called_once_with(provider._service)
        provider._auth.has_scope.assert_not_called()


class TestUnsupportedProviders:
    def test_base_defaults_raise_not_implemented(self):
        from iobox.providers.base import EmailProvider

        # The unbound defaults, as an Outlook-like provider that doesn't override them sees them.
        for name, args in (
            ("preview_filter", (FilterCriteria(from_addr="x"),)),
            ("list_filters", ()),
            ("create_filter", (FilterCriteria(from_addr="x"), FilterAction(mark_read=True))),
            ("delete_filter", ("f1",)),
        ):
            with pytest.raises(NotImplementedError, match="not supported"):
                getattr(EmailProvider, name)(MagicMock(), *args)

    def test_outlook_does_not_override_filters(self):
        pytest.importorskip("O365")
        from iobox.providers.base import EmailProvider
        from iobox.providers.o365.email import OutlookProvider

        for name in ("preview_filter", "list_filters", "create_filter", "delete_filter"):
            assert getattr(OutlookProvider, name) is getattr(EmailProvider, name)
