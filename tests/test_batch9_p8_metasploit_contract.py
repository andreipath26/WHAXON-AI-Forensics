"""Batch 9 P8: bounded Metasploit/Armitage contract tests."""
from __future__ import annotations

import copy

import pytest

from whaxon.core.metasploit_contract import (
    ENTITY_KINDS,
    build_contract,
    capability_inventory,
    normalize_inventory,
)


def test_normalizes_all_metasploit_surfaces_and_is_bounded():
    raw = {kind: {str(i): {"name": f"{kind}-{i}"} for i in range(5)} for kind in ENTITY_KINDS}
    result = normalize_inventory(raw, limit=2)
    assert tuple(result["entities"]) == ENTITY_KINDS
    assert result["counts"] == {kind: 2 for kind in ENTITY_KINDS}
    assert result["inventory_only"] is True
    assert all(row["kind"] == kind[:-1] for kind in ENTITY_KINDS for row in result["entities"][kind])


def test_redacts_secrets_and_limits_nested_metadata_without_mutating_input():
    raw = {"sessions": [{"id": "7", "username": "alice", "password": "do-not-return", "nested": {"token": "secret"}}]}
    original = copy.deepcopy(raw)
    result = normalize_inventory(raw)
    assert raw == original
    data = result["entities"]["sessions"][0]["data"]
    assert data["password"] == "[redacted]"
    assert data["nested"]["token"] == "[redacted]"


def test_readiness_does_not_grant_authorization():
    rows = capability_inventory({"modules": ["exploit/windows/test"]}, readiness="end_to_end_verified")
    assert len(rows) == len(ENTITY_KINDS)
    assert all(row["readiness"] == "end_to_end_verified" for row in rows)
    assert all(row["authorization_required"] is True for row in rows)
    assert all(row["authorization_granted"] is False for row in rows)

    granted = capability_inventory({}, authorization_granted=True, authorization_basis="explicit test grant")
    assert all(row["authorization_granted"] is True for row in granted)
    assert all(row["readiness"] == "registered" for row in granted)


def test_contract_has_stable_envelope_and_rejects_unbounded_inputs():
    contract = build_contract({"jobs": {"j1": {"state": "running"}}})
    assert contract["schema_version"] == "metasploit-contract.v1"
    assert contract["readiness"]["status"] == "registered"
    assert contract["authorization"] == {
        "required": True, "granted": False,
        "basis": "no_dispatch_authorization_present",
    }
    assert contract["capabilities"][0]["capability_id"] == "metasploit.modules"
    assert contract["entities"]["jobs"][0]["id"] == "j1"
    with pytest.raises(ValueError):
        normalize_inventory({}, limit=0)
    with pytest.raises(ValueError):
        capability_inventory({}, readiness="ready")
    with pytest.raises(TypeError):
        capability_inventory({}, authorization_granted=1)
