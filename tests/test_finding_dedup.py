"""Tests for stable finding fingerprints (A132) and deduplication pools (A133)."""
from __future__ import annotations

from whaxon.core.finding_dedup import (
    FindingDeduplicationPool,
    deduplicate_findings,
    finding_fingerprint,
)
from whaxon.core.findings import Finding


def test_fingerprint_ignores_volatile_fields_and_whitespace() -> None:
    f1 = Finding(
        kind="xss",
        severity="medium",
        source="dalfox",
        cwe="cwe-79",
        data={
            "url": "https://example.invalid/search",
            "parameter": "q",
            "timestamp": "2026-12-23T10:00:00Z",
            "job_id": "job-1",
        },
    )
    f2 = Finding(
        kind=" XSS ",
        severity="high",
        source="nuclei",
        cwe="CWE-79",
        data={
            "url": "https://example.invalid/search",
            "parameter": " q ",
            "timestamp": "2026-12-23T11:00:00Z",
            "job_id": "job-2",
        },
    )
    assert finding_fingerprint(f1) == finding_fingerprint(f2)
    assert finding_fingerprint(f1, include_source=True) != finding_fingerprint(
        f2, include_source=True
    )


def test_dedup_pool_retains_highest_severity_and_all_sources() -> None:
    low = Finding(
        kind="open_port",
        severity="low",
        source="nmap",
        data={"host": "10.0.0.5", "port": 22, "protocol": "tcp"},
    )
    medium = Finding(
        kind="open_port",
        severity="medium",
        source="masscan",
        data={"host": "10.0.0.5", "port": 22, "protocol": "tcp"},
    )
    other = Finding(
        kind="open_port",
        severity="info",
        source="nmap",
        data={"host": "10.0.0.5", "port": 80, "protocol": "tcp"},
    )

    pool = FindingDeduplicationPool()
    is_new_1, fp1 = pool.add(low)
    is_new_2, fp2 = pool.add(medium)
    is_new_3, fp3 = pool.add(other)

    assert is_new_1 is True
    assert is_new_2 is False
    assert is_new_3 is True
    assert fp1 == fp2
    assert fp1 != fp3

    snap = pool.snapshot()
    assert snap.total_seen == 3
    assert snap.duplicate_count == 1
    assert len(snap.unique_findings) == 2
    assert snap.unique_findings[0].severity == "medium"
    assert snap.sources_by_fingerprint[fp1] == ("nmap", "masscan")


def test_deduplicate_findings_helper() -> None:
    f1 = Finding(kind="sqli", severity="high", source="sqlmap", data={"url": "https://a.test/id"})
    f2 = Finding(kind="sqli", severity="high", source="sqlmap", data={"url": "https://a.test/id"})
    res = deduplicate_findings([f1, f2])
    assert len(res.unique_findings) == 1
    assert res.duplicate_count == 1
