"""Batch 4 slice C: Impacket catalog/provider coverage and readiness truth."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from whaxon.adapters.impacket import ImpacketAdapter
from whaxon.core import Core
from whaxon.core.provider_execution import provider_capability_identity_is_known

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "src" / "whaxon" / "data" / "tools.json"


def _impacket_catalog_row() -> dict:
    document = json.loads(CATALOG.read_text(encoding="utf-8"))
    return next(row for row in document["tools"] if row["id"] == "impacket")


def _catalog_row(tool_id: str) -> dict:
    document = json.loads(CATALOG.read_text(encoding="utf-8"))
    return next(row for row in document["tools"] if row["id"] == tool_id)


def test_impacket_catalog_declares_only_admitted_typed_capabilities() -> None:
    row = _impacket_catalog_row()
    assert row["binary"] == "impacket-secretsdump"
    assert row["v2_capability_ids"] == [
        "tool.impacket",
        "session.smb.secretsdump",
        "session.smb.shares",
        "session.smb.list",
    ]
    assert all(provider_capability_identity_is_known(item) for item in row["v2_capability_ids"])


def test_wmi_catalog_declares_command_and_fixed_typed_operations() -> None:
    row = _catalog_row("wmi_exec")
    assert row["v2_capability_ids"] == [
        "session.wmi.command",
        "session.wmi.identity",
        "session.wmi.system_info",
        "session.wmi.hostname",
    ]
    assert all(provider_capability_identity_is_known(item) for item in row["v2_capability_ids"])


def test_impacket_catalog_capabilities_have_matching_core_bindings(tmp_path) -> None:
    core = Core(tmp_path)
    declared = set(_impacket_catalog_row()["v2_capability_ids"])
    bound = {
        manifest.capability_id
        for provider in core._provider_candidates
        for manifest in provider.bindings()
        if getattr(provider, "PROVIDER_ID", None) == "whaxon.session.smb"
    }
    assert declared <= bound
    assert {
        "tool.impacket", "session.smb.secretsdump", "session.smb.shares",
        "session.smb.list",
    } <= bound
    command_bound = {
        manifest.capability_id
        for provider in core._provider_candidates
        for manifest in provider.bindings()
        if getattr(provider, "PROVIDER_ID", None) == "whaxon.session.command"
    }
    assert set(_catalog_row("wmi_exec")["v2_capability_ids"]) <= command_bound


def test_impacket_readiness_is_truthful_and_requires_sensitive_evidence_key(tmp_path, monkeypatch) -> None:
    core = Core(tmp_path)
    monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda name: "/usr/bin/" + name)
    monkeypatch.setenv("WHAXON_SMB_PASS", "test-password")
    monkeypatch.delenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", raising=False)

    rows = {
        row["capability_id"]: row
        for row in core.capability_inventory()
        if row.get("provider_id") == "whaxon.session.smb"
    }
    secrets = rows["session.smb.secretsdump"]
    alias = rows["tool.impacket"]
    assert secrets["installed"] is True
    assert secrets["executable"] is True
    assert secrets["readiness"] == "blocked"
    assert secrets["reason"] == "sensitive_evidence_key_missing_or_unsafe"
    assert secrets["sensitive_evidence_key_ready"] is False
    assert alias["readiness"] == "blocked"
    assert alias["reason"] == "sensitive_evidence_key_missing_or_unsafe"


def test_impacket_legacy_adapter_cannot_become_an_execution_authority() -> None:
    with pytest.raises(RuntimeError, match="approved Engine V2 workflow"):
        ImpacketAdapter().run_module("impacket", "secretsdump 127.0.0.1")
