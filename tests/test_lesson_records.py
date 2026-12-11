"""Tests for deterministic, review-gated lesson records."""
from __future__ import annotations

import json
import unittest

from whaxon.core.lesson_records import (
    Applicability,
    ConfidenceInputs,
    ShadowEvaluation,
    SourceRecordRef,
    create_lesson,
    eligible_lessons,
    review_lesson,
    revise_lesson,
    stable_lesson_id,
    summarize_usefulness,
    withdraw_lesson,
)

NOW = "2026-12-11T12:00:00Z"


def ref(record_id: str, suffix: str = "a") -> SourceRecordRef:
    return SourceRecordRef(
        record_type="finding",
        record_id=record_id,
        record_digest=(suffix * 64)[:64],
    )


def confidence(**updates) -> ConfidenceInputs:
    values = {
        "evidence_quality": 0.9,
        "target_similarity": 0.8,
        "applicability": 0.85,
        "reviewer_reliability": 0.95,
        "age_days": 0,
    }
    values.update(updates)
    return ConfidenceInputs(**values)


def lesson(*, outcome="positive", assessment_id="assessment-1", sources=None):
    refs = tuple(sources or (ref("finding-1"), ref("evidence-1", "b")))
    return create_lesson(
        assessment_id=assessment_id,
        outcome=outcome,
        statement="A verified authentication weakness recurred on the assessed service.",
        applicability=Applicability(
            target_ids=("asset-1",), asset_kinds=("web_service",),
            capability_ids=("http.headers",),
        ),
        confidence_inputs=confidence(),
        source_refs=refs,
        created_at=NOW,
        created_by="reviewer-seed",
    )


class LessonRecordTests(unittest.TestCase):
    def test_ids_are_stable_across_source_order_and_serialization_is_json_safe(self):
        refs = (ref("finding-1"), ref("evidence-1", "b"))
        self.assertEqual(
            stable_lesson_id("assessment-1", "positive", refs),
            stable_lesson_id("assessment-1", "positive", tuple(reversed(refs))),
        )
        record = lesson(sources=refs)
        self.assertEqual(record.lesson_id, stable_lesson_id("assessment-1", "positive", refs))
        self.assertEqual(json.loads(json.dumps(record.to_dict()))["schema_version"], "whaxon.lesson.v1")
        self.assertEqual(record.to_dict()["confidence_inputs"]["score"], record.confidence_inputs.score)

    def test_source_reference_digest_and_confidence_inputs_are_validated(self):
        with self.assertRaises(ValueError):
            SourceRecordRef("finding", "f1", "not-a-digest")
        with self.assertRaises(ValueError):
            confidence(target_similarity=1.1)
        with self.assertRaises(ValueError):
            confidence(age_days=-1)
        with self.assertRaises(ValueError):
            confidence(evidence_quality=float("nan"))

    def test_positive_negative_and_inconclusive_outcomes_are_supported(self):
        for outcome in ("positive", "negative", "inconclusive"):
            with self.subTest(outcome=outcome):
                self.assertEqual(lesson(outcome=outcome).outcome, outcome)

    def test_lesson_is_not_retrievable_until_reviewed_and_is_assessment_isolated(self):
        pending = lesson()
        self.assertEqual(eligible_lessons(
            [pending], assessment_id="assessment-1", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        ), ())
        accepted = review_lesson(
            pending, reviewer="operator-1", decision="accepted", reviewed_at=NOW,
        )
        self.assertEqual(len(eligible_lessons(
            [accepted], assessment_id="assessment-1", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        )), 1)
        self.assertEqual(eligible_lessons(
            [accepted], assessment_id="assessment-2", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        ), ())

    def test_applicability_and_confidence_ordering_are_deterministic(self):
        first = review_lesson(lesson(), reviewer="operator", decision="accepted", reviewed_at=NOW)
        low = review_lesson(
            create_lesson(
                assessment_id="assessment-1", outcome="negative", statement="Less supported.",
                applicability=Applicability(target_ids=("other-asset",)),
                confidence_inputs=confidence(evidence_quality=0.2),
                source_refs=(ref("finding-2", "c"),), created_at=NOW, created_by="operator",
            ),
            reviewer="operator", decision="accepted", reviewed_at=NOW,
        )
        selected = eligible_lessons(
            [low, first], assessment_id="assessment-1", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        )
        self.assertEqual(selected, (first,))

    def test_review_requires_pending_state_and_named_reviewer(self):
        record = lesson()
        accepted = review_lesson(record, reviewer="operator", decision="accepted", reviewed_at=NOW)
        with self.assertRaises(ValueError):
            review_lesson(accepted, reviewer="operator-2", decision="rejected", reviewed_at=NOW)
        with self.assertRaises(ValueError):
            review_lesson(record, reviewer="", decision="accepted", reviewed_at=NOW)

    def test_revision_has_stable_lineage_and_replaces_prior_revision_in_retrieval(self):
        original = review_lesson(lesson(), reviewer="operator", decision="accepted", reviewed_at=NOW)
        revised = revise_lesson(
            original, statement="Corrected finding interpretation.", applicability=original.applicability,
            confidence_inputs=confidence(evidence_quality=0.95), source_refs=original.source_refs,
            created_at=NOW, created_by="operator-2",
        )
        accepted_revision = review_lesson(
            revised, reviewer="operator-2", decision="accepted", reviewed_at=NOW,
        )
        self.assertEqual(accepted_revision.lesson_id, original.lesson_id)
        self.assertEqual(accepted_revision.version, 2)
        self.assertEqual(accepted_revision.supersedes_revision_id, original.revision_id)
        selected = eligible_lessons(
            [original, accepted_revision], assessment_id="assessment-1", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        )
        self.assertEqual(selected, (accepted_revision,))

    def test_withdrawal_requires_reason_and_prevents_retrieval(self):
        accepted = review_lesson(lesson(), reviewer="operator", decision="accepted", reviewed_at=NOW)
        with self.assertRaises(ValueError):
            withdraw_lesson(accepted, actor="operator", at=NOW, reason="")
        withdrawn = withdraw_lesson(
            accepted, actor="operator", at=NOW, reason="Source finding was corrected.",
        )
        self.assertEqual(withdrawn.review_state, "withdrawn")
        self.assertEqual(eligible_lessons(
            [withdrawn], assessment_id="assessment-1", target_id="asset-1",
            asset_kind="web_service", capability_id="http.headers",
        ), ())

    def test_confidence_has_reproducible_recency_decay(self):
        recent = confidence(age_days=0).score
        old = confidence(age_days=3650).score
        self.assertAlmostEqual(old, recent / 2, places=5)

    def test_shadow_evaluation_is_side_effect_free_and_usefulness_metrics_are_explicit(self):
        record = lesson()
        useful = ShadowEvaluation(
            assessment_id="assessment-1", lesson_revision_id=record.revision_id,
            evaluation_key="task-1", usefulness="useful", relevance=0.9,
            recorded_at=NOW, rationale="Matched the reviewed observation.",
        )
        no = ShadowEvaluation(
            assessment_id="assessment-1", lesson_revision_id=record.revision_id,
            evaluation_key="task-2", usefulness="not_useful", relevance=0.2,
            recorded_at=NOW, rationale="Applicability did not match the test outcome.",
        )
        uncertain = ShadowEvaluation(
            assessment_id="assessment-1", lesson_revision_id=record.revision_id,
            evaluation_key="task-3", usefulness="inconclusive", relevance=0.5,
            recorded_at=NOW, rationale="Insufficient ground truth.",
        )
        self.assertFalse(useful.affects_execution)
        self.assertTrue(useful.evaluation_id.startswith("shadow_"))
        metrics = summarize_usefulness((useful, no, uncertain))
        self.assertEqual(metrics["evaluation_count"], 3)
        self.assertEqual(metrics["decided_count"], 2)
        self.assertEqual(metrics["usefulness_rate"], 0.5)
        self.assertAlmostEqual(metrics["mean_relevance"], 0.533333)
        with self.assertRaises(ValueError):
            ShadowEvaluation(
                assessment_id="assessment-1", lesson_revision_id=record.revision_id,
                evaluation_key="bad", usefulness="useful", relevance=1,
                recorded_at=NOW, rationale="Must remain shadow-only.", affects_execution=True,
            )

    def test_empty_usefulness_summary_has_zero_denominators(self):
        self.assertEqual(summarize_usefulness(()), {
            "evaluation_count": 0, "useful_count": 0, "not_useful_count": 0,
            "inconclusive_count": 0, "decided_count": 0, "usefulness_rate": 0.0,
            "mean_relevance": 0.0,
        })


if __name__ == "__main__":
    unittest.main()

