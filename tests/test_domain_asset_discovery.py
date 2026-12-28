from __future__ import annotations

import pytest

from whaxon.core.domain_asset_discovery import (
    AssetDiscoveryCandidate,
    DomainAssetInventory,
    DomainInputError,
    discover_domain_assets,
)
from whaxon.core.findings import Finding


class Decision:
    def __init__(self, allowed: bool, rule: str = ""):
        self.allowed = allowed
        self.matched_rule = rule


def test_root_and_wildcard_inputs_are_canonicalized_and_validated():
    assert DomainAssetInventory.empty("*.Example.TEST.").domain.root_domain == "example.test"
    assert DomainAssetInventory.empty("*.example.test").domain.contains("api.example.test")
    assert not DomainAssetInventory.empty("example.test").domain.contains("api.example.test")
    with pytest.raises(DomainInputError):
        DomainAssetInventory.empty("https://example.test")
    with pytest.raises(DomainInputError):
        DomainAssetInventory.empty("192.0.2.1")


def test_dns_and_subdomain_findings_become_only_authorized_assets():
    findings = [
        Finding("hostname", "info", "theharvester", {"host": "API.Example.TEST"}, "api"),
        Finding("dns_a", "info", "dnsrecon", {"name": "db.example.test", "address": "192.0.2.9"}),
        Finding("hostname", "info", "theharvester", {"host": "outside.test"}, "outside"),
        Finding("open_port", "info", "nmap", {"port": 443}, "ignored"),
    ]

    def authorize(host):
        return Decision(host == "example.test" or host.endswith(".example.test"), "*.example.test")

    result = discover_domain_assets(
        "*.Example.TEST.", findings, authorize=authorize, observed_at=100.0,
    )
    assert [item.target for item in result.assets] == [
        "api.example.test", "db.example.test", "example.test",
    ]
    assert all(item.state == "active" for item in result.assets)
    api = next(item for item in result.assets if item.target == "api.example.test")
    assert api.provenance["discovery_source"] == "dns-subdomain-discovery"
    assert api.provenance["sources"] == ["theharvester"]
    assert len(api.provenance["source_record_ids"]) == 1
    assert not any(item["target"] == "outside.test" for item in result.rejected)


def test_inventory_merge_preserves_first_seen_and_marks_missing_hosts_stale():
    def allow(_host):
        return Decision(True, "example.test")

    first = discover_domain_assets(
        "*.example.test",
        [Finding("hostname", "info", "dns", {"host": "api.example.test"}, "api")],
        authorize=allow, observed_at=10,
    )
    inventory = DomainAssetInventory.empty("*.example.test")
    inventory.apply(first, observed_at=10)
    second = discover_domain_assets("*.example.test", [], authorize=allow, observed_at=20)
    inventory.apply(second, observed_at=20)
    api = next(item for item in inventory.candidates if item.target == "api.example.test")
    assert api.state == "stale"
    assert api.first_seen == 10
    assert api.last_seen == 20
    assert next(item for item in inventory.candidates if item.target == "example.test").state == "active"


def test_inventory_sync_uses_active_typed_assets_and_source_metadata():
    calls = {}

    class Store:
        def sync_inventory_snapshot(self, *args, **kwargs):
            calls["args"] = args
            calls["kwargs"] = kwargs
            return {"sync_id": "sync-1"}

    inventory = DomainAssetInventory.empty("example.test")
    inventory.apply(discover_domain_assets("example.test", [], authorize=lambda _: True, observed_at=1))
    assert inventory.sync(
        Store(), organization_id="org", assessment_id="assessment", principal_id="owner",
    ) == {"sync_id": "sync-1"}
    assert calls["args"][0:3] == ("assessment", "dns-subdomain-discovery", "1")
    assert calls["args"][3][0].target == "example.test"
    assert calls["kwargs"]["complete"] is True
    assert calls["kwargs"]["source_metadata"]["domain"]["root_domain"] == "example.test"


def test_candidate_rejects_non_hostname_and_unknown_state():
    with pytest.raises(ValueError):
        AssetDiscoveryCandidate("a", "https://example.test", "domain_host", "active", 1, 1)
    with pytest.raises(ValueError):
        AssetDiscoveryCandidate("a", "example.test", "domain_host", "new", 1, 1)
