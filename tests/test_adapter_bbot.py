"""Registered adapter coverage for imported BBOT JSONL output."""
from whaxon.adapters import get_adapter


def test_bbot_adapter_is_registered_and_parses_stdout_only():
    adapter = get_adapter("bbot")
    assert adapter is not None
    findings = adapter.parse([
        ("stdout", '{"type":"DNS_NAME","data":"WWW.Example.test."}'),
        ("stderr", '{"type":"IP_ADDRESS","data":"192.0.2.1"}'),
    ])
    assert len(findings) == 1
    assert findings[0].source == "bbot"
    assert findings[0].data["host"] == "www.example.test"
