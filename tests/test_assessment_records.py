"""Standalone tests for the Stage 1 assessment record contracts."""
from __future__ import annotations

import math
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from whaxon.core import assessment_records as records


def canonical_target(value):
    """Test double for WHAXON's existing core target identity function."""
    mapping = {
        "https://EXAMPLE.test:8443/path": ("example.test", "url"),
        "example.test": ("example.test", "host"),
        "192.0.2.10": ("192.0.2.10", "ip"),
    }
    return mapping.get(value, ("", "host"))


class AssessmentRecordTests(unittest.TestCase):
    def setUp(self):
        self.org = records.Organization(id="org-01", name="Example Org")
        self.assessment = records.Assessment(
            id="assessment-01",
            organization_id=self.org.id,
            name="Quarterly assessment",
        )

    def test_organization_round_trip_and_frozen_identity(self):
        record = self.org
        self.assertEqual(records.Organization.from_dict(record.to_dict()), record)
        with self.assertRaises(FrozenInstanceError):
            record.id = "org-02"

    def test_assessment_is_bound_to_one_organization(self):
        self.assessment.validate_organization(self.org)
        with self.assertRaises(ValueError):
            self.assessment.validate_organization(
                records.Organization(id="org-other", name="Other")
            )
        self.assertEqual(
            records.Assessment.from_dict(self.assessment.to_dict()),
            self.assessment,
        )

    def test_asset_uses_canonical_target_and_round_trips(self):
        with patch.object(records, "normalize_target", side_effect=canonical_target) as parser:
            asset = records.Asset(
                id="asset-01",
                organization_id=self.org.id,
                assessment_id=self.assessment.id,
                target="https://EXAMPLE.test:8443/path",
                asset_type="web_service",
                display_name="Example",
            )
        parser.assert_called_once_with("https://EXAMPLE.test:8443/path")
        self.assertEqual(asset.target, "example.test")
        self.assertEqual(asset.target_kind, "url")
        asset.validate_assessment(self.assessment)
        with patch.object(records, "normalize_target", side_effect=canonical_target):
            self.assertEqual(records.Asset.from_dict(asset.to_dict()), asset)

    def test_asset_rejects_invalid_target_and_mismatched_assessment(self):
        with patch.object(records, "normalize_target", side_effect=canonical_target):
            with self.assertRaises(ValueError):
                records.Asset(
                    id="asset-01", organization_id=self.org.id,
                    assessment_id=self.assessment.id, target="bad target",
                )
            asset = records.Asset(
                id="asset-01", organization_id=self.org.id,
                assessment_id=self.assessment.id, target="example.test",
            )
        other_assessment = records.Assessment(
            id="assessment-other", organization_id=self.org.id, name="Other",
        )
        with self.assertRaises(ValueError):
            asset.validate_assessment(other_assessment)

    def test_asset_requires_whaxon_canonical_target_parser(self):
        with patch.object(records, "normalize_target", None), self.assertRaisesRegex(
            RuntimeError, "normalize_target",
        ):
            records.Asset(
                    id="asset-01", organization_id=self.org.id,
                    assessment_id=self.assessment.id, target="example.test",
                )

    def test_graph_record_round_trip_and_duplicate_sources_rejected(self):
        record = records.GraphRecord(
            id="finding-01",
            organization_id=self.org.id,
            assessment_id=self.assessment.id,
            record_type="finding",
            source_record_ids=("evidence-01", "job-01"),
        )
        self.assertEqual(records.GraphRecord.from_dict(record.to_dict()), record)
        with self.assertRaises(ValueError):
            records.GraphRecord(
                id="finding-02",
                organization_id=self.org.id,
                assessment_id=self.assessment.id,
                record_type="finding",
                source_record_ids=("job-01", "job-01"),
            )

    def test_relation_requires_endpoints_in_same_assessment_and_org(self):
        left = records.GraphRecord(
            id="asset-record-01", organization_id=self.org.id,
            assessment_id=self.assessment.id, record_type="asset",
        )
        right = records.GraphRecord(
            id="finding-record-01", organization_id=self.org.id,
            assessment_id=self.assessment.id, record_type="finding",
        )
        relation = records.RecordRelation(
            id="relation-01", organization_id=self.org.id,
            assessment_id=self.assessment.id, source_id=left.id,
            target_id=right.id, relation_type="supports",
        )
        relation.validate_endpoints(left, right)
        self.assertEqual(records.RecordRelation.from_dict(relation.to_dict()), relation)

        foreign = records.GraphRecord(
            id="foreign-record", organization_id="org-other",
            assessment_id="assessment-other", record_type="finding",
        )
        with self.assertRaises(ValueError):
            relation.validate_endpoints(left, foreign)

    def test_relation_rejects_self_edges(self):
        with self.assertRaises(ValueError):
            records.RecordRelation(
                id="relation-01", organization_id=self.org.id,
                assessment_id=self.assessment.id, source_id="same",
                target_id="same", relation_type="supports",
            )

    def test_outcome_round_trip_and_assessment_isolation(self):
        outcome = records.AssessmentOutcome(
            id="outcome-01",
            organization_id=self.org.id,
            assessment_id=self.assessment.id,
            outcome="inconclusive",
            summary="Retest did not establish the result.",
            source_record_ids=("finding-01", "evidence-01"),
            recorded_at=1234.5,
        )
        outcome.validate_assessment(self.assessment)
        self.assertEqual(records.AssessmentOutcome.from_dict(outcome.to_dict()), outcome)
        foreign_assessment = records.Assessment(
            id="assessment-other", organization_id="org-other", name="Other",
        )
        with self.assertRaises(ValueError):
            outcome.validate_assessment(foreign_assessment)

    def test_invalid_ids_versions_statuses_and_timestamps_are_rejected(self):
        with self.assertRaises(ValueError):
            records.Organization(id=" ", name="Example")
        with self.assertRaises(ValueError):
            records.Assessment.from_dict({
                **self.assessment.to_dict(), "schema_version": "future",
            })
        with self.assertRaises(ValueError):
            records.Assessment(
                id="assessment-02", organization_id=self.org.id,
                name="Example", status="unknown",
            )
        with self.assertRaises(ValueError):
            records.AssessmentOutcome(
                id="outcome-02", organization_id=self.org.id,
                assessment_id=self.assessment.id, outcome="completed",
                summary="", source_record_ids=(), recorded_at=math.inf,
            )


if __name__ == "__main__":
    unittest.main()

