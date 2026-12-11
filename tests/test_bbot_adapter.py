"""Regression tests for the standalone BBOT JSONL parser."""
import json
import unittest

from whaxon.core.bbot_adapter import parse_bbot_jsonl


class BbotAdapterTests(unittest.TestCase):
    def parse_one(self, event):
        findings = parse_bbot_jsonl([json.dumps(event)])
        self.assertEqual(len(findings), 1)
        return findings[0]

    def test_dns_name_and_subdomain_are_normalized(self):
        dns = self.parse_one({"type": "DNS_NAME", "data": "WWW.Example.COM."})
        self.assertEqual(dns.kind, "dns_name")
        self.assertEqual(dns.source, "bbot")
        self.assertEqual(dns.data["host"], "www.example.com")
        sub = self.parse_one({"type": "SUBDOMAIN", "data": "api.example.com"})
        self.assertEqual(sub.kind, "subdomain")

    def test_invalid_dns_and_ip_values_are_skipped(self):
        lines = [
            json.dumps({"type": "DNS_NAME", "data": "https://example.com"}),
            json.dumps({"type": "SUBDOMAIN", "data": "a..example.com"}),
            json.dumps({"type": "IP_ADDRESS", "data": "999.1.1.1"}),
            json.dumps({"type": "IP_ADDRESS", "data": "2001:0db8::1"}),
        ]
        findings = parse_bbot_jsonl(lines)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].data["ip"], "2001:db8::1")

    def test_valid_url_is_normalized_and_unsafe_urls_are_skipped(self):
        url = self.parse_one({"type": "URL", "data": "HTTPS://WWW.Example.COM:443/path?q=1"})
        self.assertEqual(url.kind, "url")
        self.assertEqual(url.data["url"], "https://www.example.com:443/path?q=1")
        lines = [
            json.dumps({"type": "URL", "data": "javascript:alert(1)"}),
            json.dumps({"type": "URL", "data": "https://user:pass@example.com/"}),
            json.dumps({"type": "URL", "data": "https://bad host/"}),
            json.dumps({"type": "URL", "data": "https://example.com:99999/"}),
            json.dumps({"type": "URL", "data": "https://example.com/#secret"}),
        ]
        self.assertEqual(parse_bbot_jsonl(lines), [])

    def test_open_port_object_and_endpoint_string(self):
        obj = self.parse_one({
            "type": "OPEN_PORT",
            "data": {"host": "Example.COM", "port": 443, "protocol": "tcp"},
        })
        self.assertEqual(obj.kind, "open_port")
        self.assertEqual(obj.data["host"], "example.com")
        self.assertEqual(obj.data["port"], 443)
        self.assertEqual(obj.data["protocol"], "tcp")
        endpoint = self.parse_one({"type": "OPEN_PORT", "data": "[2001:db8::1]:53", "protocol": "udp"})
        self.assertEqual(endpoint.data["host"], "2001:db8::1")
        self.assertEqual(endpoint.data["protocol"], "udp")

    def test_invalid_open_ports_are_skipped(self):
        for event in (
            {"type": "OPEN_PORT", "data": {"host": "example.com", "port": 0}},
            {"type": "OPEN_PORT", "data": {"host": "example.com", "port": 65536}},
            {"type": "OPEN_PORT", "data": {"host": "example.com", "port": True}},
            {"type": "OPEN_PORT", "data": {"host": "example.com", "port": 80, "protocol": "icmp"}},
            {"type": "OPEN_PORT", "data": "example.com:not-a-port"},
        ):
            self.assertEqual(parse_bbot_jsonl([json.dumps(event)]), [])

    def test_findings_preserve_severity_and_raw_line(self):
        raw = json.dumps({
            "type": "FINDING", "severity": "high",
            "data": {"description": "Exposed admin interface"},
            "url": "https://example.com/admin",
        })
        finding = parse_bbot_jsonl([raw])[0]
        self.assertEqual(finding.kind, "finding")
        self.assertEqual(finding.severity, "high")
        self.assertEqual(finding.source, "bbot")
        self.assertEqual(finding.raw_line, raw)
        self.assertEqual(finding.data["finding"], "Exposed admin interface")
        self.assertEqual(finding.data["host"], "example.com")

    def test_unknown_or_malformed_severity_defaults_to_info(self):
        finding = self.parse_one({"type": "VULNERABILITY", "severity": "impossible", "data": "Potential issue"})
        self.assertEqual(finding.severity, "info")
        self.assertEqual(finding.data["reported_severity"], "impossible")

    def test_malformed_and_unrecognized_records_are_skipped(self):
        lines = [
            "{not json",
            "[]",
            json.dumps({"type": "UNKNOWN", "data": "ignored"}),
            json.dumps({"type": "DNS_NAME", "data": None}),
            "",
        ]
        self.assertEqual(parse_bbot_jsonl(lines), [])

    def test_non_string_and_oversized_lines_are_skipped(self):
        self.assertEqual(parse_bbot_jsonl([None, 42, " "]), [])
        self.assertEqual(parse_bbot_jsonl(["x" * 1_000_001]), [])

    def test_parser_has_no_execution_side_effects(self):
        # Parsing is pure transformation over supplied strings; the module
        # intentionally imports neither subprocess nor socket.
        from whaxon.core import bbot_adapter
        self.assertFalse(hasattr(bbot_adapter, "subprocess"))
        self.assertFalse(hasattr(bbot_adapter, "socket"))


if __name__ == "__main__":
    unittest.main()

