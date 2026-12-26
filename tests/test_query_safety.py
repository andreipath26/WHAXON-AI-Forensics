"""Tests for safe SQL query shapes and sensitive-field key rotation plans (A273)."""
from __future__ import annotations

import pytest

from whaxon.core.query_safety import (
    KeyRotationPlan,
    QuerySafetyError,
    validate_safe_query_shape,
)


def test_validate_safe_query_shape_blocks_multi_statement_and_mismatch() -> None:
    assert validate_safe_query_shape("SELECT id FROM jobs WHERE id = ?", ("j-1",))
    with pytest.raises(QuerySafetyError, match="multi-statement"):
        validate_safe_query_shape("SELECT 1; DROP TABLE jobs;")
    with pytest.raises(QuerySafetyError, match="named :param"):
        validate_safe_query_shape("SELECT * FROM jobs", {"id": "j-1"})


def test_key_rotation_plan_tracks_progress() -> None:
    plan = KeyRotationPlan(active_key_id="k1")
    plan.rotate_to("k2", total_records=5)
    assert plan.retired_key_ids == ["k1"]
    assert plan.complete is False
    plan.mark_batch_rekeyed(3)
    assert plan.records_remaining == 2
    plan.mark_batch_rekeyed(5)
    assert plan.complete is True
