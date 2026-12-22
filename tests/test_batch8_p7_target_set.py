"""Focused acceptance tests for the bounded Batch 8 P7 target-set contract."""
from __future__ import annotations

import json

import pytest

from whaxon.core.target_set import TargetSetError, build_target_set, canonicalize_target


def test_mixed_inputs_are_canonical_deduplicated_and_sorted() -> None:
    result = build_target_set(
        [
            "Example.COM.",
            {"target": "example.com", "source": "scope.json", "authorization": "eng-7"},
            "192.0.2.1",
            "192.0.2.1/32",
            "https://EXAMPLE.com:443/login?b=2&a=1",
            "https://example.com/login?b=2&a=1",
            "2001:0db8::1",
        ],
        source="operator-input",
        authorization="eng-7",
    )
    assert result.identities == (
        "192.0.2.1/32",
        "example.com",
        "192.0.2.1",
        "2001:db8::1",
        "https://example.com/login?b=2&a=1",
    )
    assert [asset.kind for asset in result.assets] == ["cidr", "domain", "ip", "ip", "url"]
    assert len(result.assets[1].raw_inputs) == 2
    assert result.discovery_expanded is False


def test_cidr_is_retained_and_never_enumerated(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args, **_kwargs):
        raise AssertionError("target-set construction must not resolve or discover")

    monkeypatch.setattr("socket.getaddrinfo", fail)
    assert canonicalize_target("192.0.2.9/24") == ("192.0.2.0/24", "cidr")
    result = build_target_set(["192.0.2.9/24"], source="manifest", authorization="eng-7")
    assert result.identities == ("192.0.2.0/24",)


def test_exclusions_are_exact_explicit_and_retained() -> None:
    result = build_target_set(
        ["example.com", "api.example.com", "https://example.com/"],
        exclusions=["example.com", "example.com."],
        source="manifest",
        authorization="eng-7",
    )
    assert result.identities == ("api.example.com", "https://example.com/")
    assert [(item.identity, item.kind) for item in result.exclusions] == [("example.com", "domain")]


def test_provenance_is_required_and_deduplication_does_not_lose_evidence() -> None:
    with pytest.raises(TargetSetError, match="explicit provenance"):
        build_target_set(["example.com"])
    result = build_target_set(
        [
            {"target": "EXAMPLE.com", "source": "scope.json", "authorization": "eng-7"},
            {"target": "example.com.", "source": "operator", "authorization": "eng-7"},
        ]
    )
    assert len(result.assets) == 1
    assert {(p.source, p.authorization) for p in result.assets[0].provenance} == {
        ("scope.json", "eng-7"), ("operator", "eng-7")
    }
    assert len(result.assets[0].raw_inputs) == 2


def test_contract_is_deterministically_serializable_and_bounded() -> None:
    result = build_target_set(["b.example", "a.example"], source="manifest", authorization="eng-7", max_assets=2)
    first = result.canonical_json()
    assert json.loads(first)["discovery_expanded"] is False
    assert first == result.canonical_json()
    with pytest.raises(TargetSetError, match="max_assets"):
        build_target_set(["a.example", "b.example", "c.example"], source="manifest", authorization="eng-7", max_assets=2)


@pytest.mark.parametrize("value", ["ftp://example.com", "example.com/path", "https://user@example.com", "", "bad host"])
def test_ambiguous_or_unsupported_inputs_fail_closed(value: str) -> None:
    with pytest.raises(TargetSetError):
        canonicalize_target(value)
