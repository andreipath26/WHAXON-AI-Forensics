"""Read-only provider readiness reports distinguish registration from use."""
from types import SimpleNamespace

import whaxon.adapters
import whaxon.core.providers as provider_module
from whaxon.core.capabilities import CapabilityRegistry
from whaxon.core.providers import CatalogAdapterProvider, SemanticOperationProvider


class _Catalog:
    def __init__(self):
        self.tools = {
            name: SimpleNamespace(id=name, binary=name, available=True, transport="cli")
            for name in ("nmap", "wapiti", "wapiti_getcookie")
        }

    def list(self):
        return list(self.tools.values())

    def get(self, name):
        return self.tools.get(name)


def _providers(monkeypatch):
    monkeypatch.setattr(whaxon.adapters, "get_adapter", lambda name: object())
    monkeypatch.setattr(provider_module.shutil, "which", lambda name: f"/fake/{name}")
    registry = CapabilityRegistry()
    bridge = CatalogAdapterProvider(
        catalog=_Catalog(), runner=SimpleNamespace(), store=SimpleNamespace(), registry=registry,
    )
    return bridge, SemanticOperationProvider(bridge, registry), registry


def _rows(provider):
    return {row["capability_id"]: row for row in provider.inventory()}


def test_catalog_readiness_does_not_claim_removed_adapter_is_executable(monkeypatch):
    bridge, semantic, registry = _providers(monkeypatch)
    before = registry.digest
    assert _rows(bridge)["tool.nmap"]["executable"] is True
    monkeypatch.setattr(
        whaxon.adapters, "get_adapter", lambda name: None if name == "nmap" else object(),
    )
    for provider, capability in ((bridge, "tool.nmap"), (semantic, "network.services.discover")):
        row = _rows(provider)[capability]
        assert row["installed"] is True
        assert row["adapter_registered"] is False
        assert row["executable"] is False
        assert row["readiness"] == "blocked"
        assert row["reason"] == "registered_adapter_disappeared"
        assert row["qualification_status"] == "not_qualified"
    assert registry.digest == before


def test_semantic_manifest_missing_reports_stale_alias_only(monkeypatch):
    bridge, semantic, registry = _providers(monkeypatch)
    original_list = registry.list
    monkeypatch.setattr(registry, "list", lambda capability=None: (
        [] if capability == "network.services.discover" else original_list(capability)
    ))
    assert _rows(bridge)["tool.nmap"]["executable"] is True
    row = _rows(semantic)["network.services.discover"]
    assert row["registered"] is False
    assert row["executable"] is False
    assert row["readiness"] == "blocked"
    assert row["reason"] == "semantic_manifest_binding_mismatch"


def test_wapiti_partial_contracts_are_explicit_even_when_binary_present(monkeypatch):
    bridge, semantic, registry = _providers(monkeypatch)
    before = registry.digest
    for provider, scan_id, cookie_id in (
        (bridge, "tool.wapiti", "tool.wapiti_getcookie"),
        (semantic, "web.application.scan", "web.cookies.capture"),
    ):
        rows = _rows(provider)
        scan, cookie = rows[scan_id], rows[cookie_id]
        assert scan["installed"] is True
        assert scan["implementation_status"] == "partial"
        assert scan["input_contract"] == "fixed_catalog_defaults_only"
        assert scan["qualification_status"] == "not_qualified"
        assert cookie["registered"] is True
        assert cookie["installed"] is True
        assert cookie["executable"] is False
        assert cookie["implementation_status"] == "partial"
        assert cookie["qualification_status"] == "not_qualified"
        assert cookie["reason"] == "output_evidence_contract_not_wired"
        assert cookie["readiness"] == "blocked"
    assert registry.digest == before
