"""P1 coverage for durable traffic archive and query validation."""
from __future__ import annotations

import pytest

from whaxon.core.traffic_store import TrafficStore


def _capture(store: TrafficStore, assessment_id: str = "a1"):
    return store.capture(
        assessment_id=assessment_id,
        method="GET",
        url="https://example.test/api",
        status_code=200,
    )


def test_archive_hides_but_does_not_destroy_assessment_traffic(tmp_path) -> None:
    store = TrafficStore(tmp_path / "traffic.db")
    record = _capture(store)

    assert store.archive(assessment_id="a1") == 1
    assert store.search(assessment_id="a1") == []
    archived = store.search(assessment_id="a1", include_archived=True)
    assert [item.record_id for item in archived] == [record.record_id]
    assert archived[0].archived_at is not None
    assert store.get(record.record_id).record_id == record.record_id


def test_archive_before_only_marks_older_records(tmp_path) -> None:
    store = TrafficStore(tmp_path / "traffic.db")
    first = _capture(store)
    second = _capture(store)

    assert store.archive(assessment_id="a1", before=second.captured_at) == 1
    records = store.search(assessment_id="a1", include_archived=True)
    assert records[0].record_id == second.record_id
    assert records[0].archived_at is None
    assert next(item for item in records if item.record_id == first.record_id).archived_at is not None


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"limit": True}, ValueError),
        ({"limit": 0}, ValueError),
        ({"limit": 1001}, ValueError),
        ({"host": "\x7f"}, ValueError),
        ({"url_contains": "\x7f"}, ValueError),
        ({"include_archived": "yes"}, TypeError),
    ],
)
def test_search_rejects_ambiguous_query_bounds(tmp_path, kwargs, error) -> None:
    store = TrafficStore(tmp_path / "traffic.db")
    with pytest.raises(error):
        store.search(**kwargs)


def test_get_rejects_noncanonical_record_ids(tmp_path) -> None:
    store = TrafficStore(tmp_path / "traffic.db")
    _capture(store)

    assert store.get("not-a-record") is None
