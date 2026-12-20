"""Contract tests for standalone Stage 1 provenance records."""
import hashlib
import unittest
from dataclasses import FrozenInstanceError

from whaxon.core.provenance import (
    ArtifactHash,
    EvidenceReference,
    GraphRelation,
    RecordReference,
    SourceProvenance,
    UnresolvedOutcomeRecord,
)

ASSESSMENT = "assessment-1"
STAMP = "2026-12-11T12:00:00Z"


def ref(kind="finding", record_id="finding-1", assessment_id=ASSESSMENT):
    return RecordReference(kind, record_id, assessment_id)


def provenance():
    return SourceProvenance(
        assessment_id=ASSESSMENT,
        source_type="tool_import",
        source_id="har-job-1",
        acquired_at=STAMP,
        recorded_by="operator-1",
        source_ref=ref("job", "job-1"),
    )


def evidence(evidence_id="evidence-1"):
    return EvidenceReference(
        evidence_id=evidence_id,
        assessment_id=ASSESSMENT,
        source_ref=ref(),
        provenance=provenance(),
        artifact_hash=ArtifactHash.from_bytes(b"fixture bytes"),
    )


class ProvenanceContractTests(unittest.TestCase):
    def test_artifact_hash_calculates_and_checks_bytes(self):
        digest = ArtifactHash.from_bytes(b"abc")
        self.assertEqual(digest.sha256, hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(digest.size_bytes, 3)
        self.assertTrue(digest.matches(b"abc"))
        self.assertFalse(digest.matches(b"abd"))
        self.assertEqual(ArtifactHash.from_json(digest.to_json()), digest)

    def test_artifact_hash_rejects_bad_digest_and_size(self):
        with self.assertRaises(ValueError):
            ArtifactHash("ABC", 0)
        with self.assertRaises(ValueError):
            ArtifactHash("0" * 64, -1)
        with self.assertRaises(ValueError):
            ArtifactHash("0" * 64, True)

    def test_records_are_frozen_and_timestamps_are_canonicalized(self):
        item = provenance()
        self.assertEqual(item.acquired_at, "2026-12-11T12:00:00.000000Z")
        with self.assertRaises(FrozenInstanceError):
            item.source_id = "changed"

    def test_references_and_evidence_round_trip_canonical_json(self):
        item = evidence()
        parsed = EvidenceReference.from_json(item.to_json())
        self.assertEqual(parsed, item)
        self.assertEqual(parsed.to_json(), item.to_json())
        self.assertEqual(item.as_record_reference(), ref("evidence", "evidence-1"))

    def test_source_reference_cannot_cross_assessment_boundary(self):
        with self.assertRaises(ValueError):
            SourceProvenance(
                assessment_id=ASSESSMENT,
                source_type="tool",
                source_id="scanner-1",
                acquired_at=STAMP,
                recorded_by="operator-1",
                source_ref=ref("job", "job-1", "another-assessment"),
            )

    def test_evidence_provenance_must_share_assessment(self):
        other = SourceProvenance(
            assessment_id="assessment-2",
            source_type="tool",
            source_id="scanner-2",
            acquired_at=STAMP,
            recorded_by="operator-1",
        )
        with self.assertRaises(ValueError):
            EvidenceReference(
                "evidence-2", ASSESSMENT, ref(), other,
            )

    def test_graph_relation_supports_contradicts_and_context(self):
        for kind in ("supports", "contradicts", "context"):
            item = GraphRelation(
                relation_id=f"relation-{kind}",
                assessment_id=ASSESSMENT,
                source_ref=ref("goal", "goal-1"),
                relation=kind,
                target_ref=ref("evidence", "evidence-1"),
                recorded_at=STAMP,
                provenance=provenance(),
            )
            self.assertEqual(GraphRelation.from_json(item.to_json()), item)

    def test_graph_relation_rejects_invalid_or_cross_assessment_edges(self):
        with self.assertRaises(ValueError):
            GraphRelation(
                "relation-1", ASSESSMENT, ref("goal", "goal-1"), "proves",
                ref("evidence", "evidence-1"), STAMP, provenance(),
            )
        with self.assertRaises(ValueError):
            GraphRelation(
                "relation-2", ASSESSMENT, ref("goal", "goal-1"), "supports",
                ref("evidence", "evidence-1", "assessment-2"), STAMP, provenance(),
            )
        with self.assertRaises(ValueError):
            GraphRelation(
                "relation-3", ASSESSMENT, ref(), "context",
                ref(), STAMP, provenance(),
            )

    def test_unresolved_outcome_records_attempt_and_evidence(self):
        item = UnresolvedOutcomeRecord(
            outcome_id="outcome-1",
            assessment_id=ASSESSMENT,
            attempt_ref=ref("attempt", "attempt-1"),
            state="unresolved",
            reason="Provider outcome requires reconciliation",
            recorded_at=STAMP,
            recorded_by="operator-1",
            evidence_refs=[evidence()],
        )
        self.assertIsInstance(item.evidence_refs, tuple)
        self.assertEqual(UnresolvedOutcomeRecord.from_json(item.to_json()), item)
        with self.assertRaises(FrozenInstanceError):
            item.evidence_refs += (evidence("evidence-2"),)

    def test_outcome_resolution_lifecycle_is_validated(self):
        with self.assertRaises(ValueError):
            UnresolvedOutcomeRecord(
                "outcome-1", ASSESSMENT, ref("attempt", "attempt-1"),
                "unresolved", "unknown", STAMP, "operator-1",
                resolved_at=STAMP,
            )
        with self.assertRaises(ValueError):
            UnresolvedOutcomeRecord(
                "outcome-2", ASSESSMENT, ref("attempt", "attempt-1"),
                "resolved", "reconciled", STAMP, "operator-1",
            )
        resolved = UnresolvedOutcomeRecord(
            "outcome-3", ASSESSMENT, ref("attempt", "attempt-1"),
            "resolved", "reconciled", STAMP, "operator-1",
            resolved_at="2026-12-11T12:30:00+01:00",
            resolution_note="Operator confirmed no effect.",
        )
        self.assertEqual(resolved.resolved_at, "2026-12-11T11:30:00.000000Z")

    def test_outcome_references_cannot_cross_assessment_or_duplicate(self):
        with self.assertRaises(ValueError):
            UnresolvedOutcomeRecord(
                "outcome-1", ASSESSMENT, ref("attempt", "attempt-1"),
                "unresolved", "unknown", STAMP, "operator-1",
                evidence_refs=[evidence("e-1"), evidence("e-1")],
            )
        cross = EvidenceReference(
            "e-cross", "assessment-2",
            ref("finding", "finding-2", "assessment-2"),
            SourceProvenance("assessment-2", "tool", "scan-2", STAMP, "operator-1"),
        )
        with self.assertRaises(ValueError):
            UnresolvedOutcomeRecord(
                "outcome-2", ASSESSMENT, ref("attempt", "attempt-1"),
                "unresolved", "unknown", STAMP, "operator-1",
                evidence_refs=[cross],
            )

    def test_deserialization_rejects_unknown_fields_and_naive_time(self):
        with self.assertRaises(ValueError):
            RecordReference.from_dict({
                "record_type": "finding", "record_id": "f1",
                "assessment_id": ASSESSMENT, "extra": True,
            })
        with self.assertRaises(ValueError):
            SourceProvenance(
                ASSESSMENT, "tool", "scan-1", "2026-12-11T12:00:00",
                "operator-1",
            )

    def test_deserialization_rejects_duplicate_members_at_any_depth(self):
        canonical = evidence().to_json()
        # A normal parser keeps only the last value, silently discarding the
        # conflicting source claim. Record contracts must reject the input.
        for ambiguous in (
            canonical.replace('"evidence_id":', '"evidence_id":"other","evidence_id":', 1),
            canonical.replace('"source_id":', '"source_id":"other","source_id":', 1),
            canonical.replace('"sha256":', '"sha256":"' + '0' * 64 + '","sha256":', 1),
        ):
            with self.subTest(ambiguous=ambiguous), self.assertRaisesRegex(ValueError, "duplicate member"):
                EvidenceReference.from_json(ambiguous)

    def test_deserialization_rejects_non_json_constants(self):
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant), self.assertRaisesRegex(ValueError, "non-finite"):
                ArtifactHash.from_json('{"sha256":"' + '0' * 64 + '","size_bytes":' + constant + '}')

    def test_text_must_be_valid_unicode_for_canonical_utf8_serialization(self):
        canonical = provenance().to_json()
        with self.assertRaises(ValueError):
            SourceProvenance.from_json(canonical.replace('operator-1', r'operator-\ud800'))
        with self.assertRaises(ValueError):
            SourceProvenance(ASSESSMENT, "tool", "scan-1", STAMP, "operator-\udfff")
        multilingual = SourceProvenance(ASSESSMENT, "tool", "scan-1", STAMP, "opérateur 日本語")
        self.assertEqual(SourceProvenance.from_json(multilingual.to_json()), multilingual)
        self.assertEqual(multilingual.to_json().encode("utf-8").decode("utf-8"), multilingual.to_json())


if __name__ == "__main__":
    unittest.main()

