from __future__ import annotations

import asyncio

import pytest
from whaxon.core.assessment_governance import (
    AssessmentExecutionRequest,
    BbotExecutionBoundary,
    ExternalIdentityAssertion,
    transition_assessment_status,
)
from whaxon.security_governor import SecurityGovernor


def _request(**overrides):
    values = {
        "request_id": "req-1",
        "organization_id": "org-1",
        "assessment_id": "assessment-1",
        "principal_id": "operator-1",
        "target": "https://Example.test/path",
        "tool_id": "bbot",
        "assessment_status": "active",
        "membership_role": "member",
        "approved": True,
        "created_at": 100.0,
    }
    values.update(overrides)
    return AssessmentExecutionRequest(**values)


def test_external_identity_is_bound_and_claims_are_hashed():
    assertion = ExternalIdentityAssertion.from_claims(
        issuer="https://id.example",
        audience="whaxon",
        subject="operator-1",
        organization_id="org-1",
        claims={"sub": "operator-1", "org": "org-1", "role": "member"},
        issued_at=100.0,
        expires_at=200.0,
    )
    assert len(assertion.claims_digest) == 64
    assertion.validate(
        expected_issuer="https://id.example",
        expected_audience="whaxon",
        now=150.0,
    )
    with pytest.raises(PermissionError, match="audience"):
        assertion.validate(
            expected_issuer="https://id.example",
            expected_audience="other",
            now=150.0,
        )
    with pytest.raises(PermissionError, match="expired"):
        assertion.validate(
            expected_issuer="https://id.example",
            expected_audience="whaxon",
            now=201.0,
        )
    assert ExternalIdentityAssertion.from_dict(assertion.to_dict()) == assertion


@pytest.mark.parametrize(
    ("current", "requested"),
    [
        ("draft", "active"),
        ("active", "paused"),
        ("paused", "active"),
        ("active", "completed"),
        ("completed", "archived"),
        ("cancelled", "archived"),
    ],
)
def test_assessment_lifecycle_allows_only_declared_transitions(current, requested):
    assert transition_assessment_status(current, requested) == requested


@pytest.mark.parametrize(
    ("current", "requested"),
    [("draft", "completed"), ("completed", "active"), ("archived", "active")],
)
def test_assessment_lifecycle_rejects_skips_and_reopens(current, requested):
    with pytest.raises(ValueError, match="not allowed"):
        transition_assessment_status(current, requested)


def test_execution_request_normalizes_target_and_requires_scope():
    request = _request()
    assert request.target == "example.test"
    request.validate(scope_checker=lambda target: target == "example.test", now=120.0)
    with pytest.raises(PermissionError, match="outside"):
        request.validate(scope_checker=lambda _target: False, now=120.0)
    with pytest.raises(PermissionError, match="active"):
        _request(assessment_status="draft").validate(
            scope_checker=lambda _target: True, now=120.0,
        )


def test_execution_request_rejects_viewer_and_stale_request():
    with pytest.raises(PermissionError, match="cannot execute"):
        _request(membership_role="viewer")
    with pytest.raises(PermissionError, match="stale"):
        _request().validate(scope_checker=lambda _target: True, now=500.0)


def test_bbot_prepare_validates_approval_scope_and_argv(tmp_path):
    boundary = BbotExecutionBoundary(
        SecurityGovernor(tmp_path),
        scope_checker=lambda target: target == "example.test",
    )
    argv = boundary.prepare(_request())
    assert argv == ("bbot", "-t", "example.test", "-f", "json")
    with pytest.raises(PermissionError, match="outside"):
        boundary.prepare(_request(target="other.example"))


class _FakeProcess:
    pid = 1234
    returncode = 0

    async def communicate(self):
        return (
            (
                b'{"type":"DNS_NAME","data":"WWW.Example.TEST."}\n'
                b'{"type":"OPEN_PORT","data":{"host":"example.test","port":443}}\n'
            ),
            None,
        )

    async def wait(self):
        return self.returncode


@pytest.mark.asyncio
async def test_bbot_execute_parses_bounded_output(monkeypatch, tmp_path):
    async def create_process(*argv, **kwargs):
        assert argv == ("bbot", "-t", "example.test", "-f", "json")
        assert kwargs["start_new_session"] is True
        return _FakeProcess()

    monkeypatch.setattr(
        "whaxon.core.assessment_governance.asyncio.create_subprocess_exec",
        create_process,
    )
    boundary = BbotExecutionBoundary(
        SecurityGovernor(tmp_path),
        scope_checker=lambda _target: True,
    )
    result = await boundary.execute(_request())
    assert result.request_id == "req-1"
    assert result.exit_code == 0
    assert len(result.findings) == 2
    assert result.findings[0].data["host"] == "www.example.test"


@pytest.mark.asyncio
async def test_bbot_timeout_kills_process_group(monkeypatch, tmp_path):
    killed = []

    class SlowProcess(_FakeProcess):
        async def communicate(self):
            await asyncio.sleep(0.05)
            return b"", None

    async def create_process(*_argv, **_kwargs):
        return SlowProcess()

    monkeypatch.setattr(
        "whaxon.core.assessment_governance.asyncio.create_subprocess_exec",
        create_process,
    )
    monkeypatch.setattr(
        "whaxon.core.assessment_governance.os.killpg",
        lambda pid, sig: killed.append((pid, sig)),
    )
    boundary = BbotExecutionBoundary(
        SecurityGovernor(tmp_path),
        scope_checker=lambda _target: True,
        timeout_s=0.001,
    )
    with pytest.raises(TimeoutError, match="timed out"):
        await boundary.execute(_request())
    assert killed
