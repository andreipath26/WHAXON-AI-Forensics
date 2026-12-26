"""End-to-end smoke coverage for the completed governance batch."""
from __future__ import annotations

from pathlib import Path

from whaxon.ai.ai_workflow_governor import AIWorkflowGovernor
from whaxon.ai.context_governor import ContextGovernor
from whaxon.ai.provider_config import ProviderConfig
from whaxon.ai.provider_governor import ProviderGovernor
from whaxon.core.assessment_integrity import AssessmentIntegrity
from whaxon.core.browser_mcp import BrowserMCPConnector
from whaxon.core.evidence_governor import EvidenceGovernor
from whaxon.core.notification_channels import email_envelope
from whaxon.core.notification_governor import NotificationGovernor
from whaxon.core.notification_outbox import NotificationOutbox
from whaxon.core.quality_governor import QualityGovernor
from whaxon.core.traffic_store import TrafficStore
from whaxon.security_governor import SecurityGovernor


def test_governance_batch_contracts(tmp_path: Path) -> None:
    context = ContextGovernor(max_context_tokens=1000, reserved_response_tokens=200)
    assert context.build(categories={"goal": "recon"}).attribution.within_budget

    providers = ProviderGovernor(providers=("local",))
    providers.register(ProviderConfig(provider="local", model="local-model"))
    assert providers.select().provider == "local"

    evidence = EvidenceGovernor(traffic=TrafficStore(tmp_path / "traffic.db"))
    record = evidence.capture_http(
        assessment_id="a1", method="GET", url="https://example.test", status_code=200
    )
    assert evidence.reference(record).assessment_id == "a1"

    integrity = AssessmentIntegrity()
    assert integrity.readiness(
        unresolved_uncertain_attempts=0,
        missing_evidence_refs=[],
        coverage_omissions_disclosed=True,
    )["ready"] is True

    notifications = NotificationGovernor(NotificationOutbox(tmp_path / "notify.db"))
    assert email_envelope("operator@example.test", subject="x", body="y").channel == "email"

    assert QualityGovernor().ai_efficiency(
        total_tokens_in=1, total_tokens_out=1, total_usd=0.0, steps=1, max_context_tokens=10
    )["total_tokens"] == 2

    assert SecurityGovernor(tmp_path).scope_policy({}) == "strict"

    ai = AIWorkflowGovernor(tmp_path / "ai")
    assert ai.objective("scan the attack surface")["verb"] == "scan"

    def transport(endpoint, body, headers, timeout):
        return '{"result":{"tools":[]}}'

    assert BrowserMCPConnector.from_endpoint(
        "https://browser.example.test", transport
    ).discover() == []
