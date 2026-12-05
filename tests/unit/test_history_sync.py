"""Unit tests for incremental sync with history types and label filters (upstream issue 5)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httplib2
import pytest
from googleapiclient.errors import HttpError

from iobox.providers.google._search import get_message_changes, get_new_messages
from iobox.providers.google.email import GmailProvider


def _service(*pages: dict) -> MagicMock:
    svc = MagicMock(name="gmail")
    svc.users.return_value.history.return_value.list.return_value.execute.side_effect = list(pages)
    return svc


def _list_kwargs(svc: MagicMock) -> list[dict]:
    return [c.kwargs for c in svc.users.return_value.history.return_value.list.call_args_list]


ADDED = {"messagesAdded": [{"message": {"id": "new-1", "labelIds": ["INBOX"]}}]}
ADDED_WITH_LABEL = {
    "messagesAdded": [{"message": {"id": "new-2", "labelIds": ["INBOX", "Label_1"]}}]
}
LABELLED = {
    "labelsAdded": [
        {"message": {"id": "old-1", "labelIds": ["Label_1", "INBOX"]}, "labelIds": ["Label_1"]}
    ]
}
OTHER_LABEL = {
    "labelsAdded": [
        {"message": {"id": "old-2", "labelIds": ["Label_1", "STARRED"]}, "labelIds": ["STARRED"]}
    ]
}


class TestGetMessageChanges:
    def test_default_is_message_added_only(self):
        svc = _service({"history": [ADDED, LABELLED], "historyId": "200"})
        assert get_message_changes(svc, "100") == (["new-1"], "200")
        assert _list_kwargs(svc)[0]["historyTypes"] == ["messageAdded"]
        assert "labelId" not in _list_kwargs(svc)[0]

    def test_label_added_reports_only_messages_that_gained_the_label(self):
        svc = _service({"history": [LABELLED, OTHER_LABEL, ADDED], "historyId": "200"})
        ids, _ = get_message_changes(svc, "100", ["labelAdded"], label_id="Label_1")
        # old-2 already had Label_1 but gained STARRED: not reported.
        assert ids == ["old-1"]
        assert _list_kwargs(svc)[0]["labelId"] == "Label_1"
        assert _list_kwargs(svc)[0]["historyTypes"] == ["labelAdded"]

    def test_both_types_with_label_and_dedupe(self):
        svc = _service(
            {"history": [ADDED, ADDED_WITH_LABEL, LABELLED], "nextPageToken": "p2"},
            {"history": [LABELLED], "historyId": "300"},
        )
        ids, latest = get_message_changes(
            svc, "100", ["messageAdded", "labelAdded"], label_id="Label_1"
        )
        assert ids == ["new-2", "old-1"]
        assert latest == "300"
        assert _list_kwargs(svc)[1]["pageToken"] == "p2"

    def test_expired_history_returns_none(self):
        svc = MagicMock()
        svc.users.return_value.history.return_value.list.return_value.execute.side_effect = (
            HttpError(httplib2.Response({"status": 404}), b"notFound")
        )
        assert get_message_changes(svc, "1", ["labelAdded"], "Label_1") is None
        assert get_new_messages(svc, "1") is None

    def test_other_errors_propagate(self):
        svc = MagicMock()
        svc.users.return_value.history.return_value.list.return_value.execute.side_effect = (
            HttpError(httplib2.Response({"status": 500}), b"boom")
        )
        with pytest.raises(HttpError):
            get_message_changes(svc, "1")

    def test_unknown_history_type_is_refused(self):
        with pytest.raises(ValueError, match="labelRemoved"):
            get_message_changes(MagicMock(), "1", ["labelRemoved"])

    def test_get_new_messages_keeps_its_list_shape(self):
        svc = _service({"history": [ADDED]})
        assert get_new_messages(svc, "100") == ["new-1"]


class TestGmailProviderPolling:
    @pytest.fixture
    def provider(self):
        p = GmailProvider(auth=MagicMock())
        p._service = MagicMock(name="gmail")
        return p

    def test_label_name_is_resolved_and_passed(self, provider):
        with (
            patch(
                "iobox.providers.google._retrieval.resolve_label_name", return_value="Label_1"
            ) as resolve,
            patch(
                "iobox.providers.google._search.get_message_changes",
                return_value=(["old-1"], "250"),
            ) as changes,
        ):
            result = provider.get_new_messages_with_token(
                "100", history_types=["messageAdded", "labelAdded"], label="gn/ingest"
            )
        resolve.assert_called_once_with(provider._service, "gn/ingest")
        changes.assert_called_once_with(
            provider._service, "100", ["messageAdded", "labelAdded"], "Label_1"
        )
        # The token comes from the history response, not a second profile call.
        assert result == (["old-1"], "250")

    def test_token_falls_back_to_profile(self, provider):
        provider._service.users.return_value.getProfile.return_value.execute.return_value = {
            "historyId": 999
        }
        with patch("iobox.providers.google._search.get_message_changes", return_value=([], None)):
            assert provider.get_new_messages_with_token("100") == ([], "999")

    def test_unknown_label_is_an_error(self, provider):
        with (
            patch(
                "iobox.providers.google._retrieval.resolve_label_name",
                side_effect=ValueError("Label 'nope' not found"),
            ),
            pytest.raises(ValueError, match="nope"),
        ):
            provider.get_new_messages("100", label="nope")
