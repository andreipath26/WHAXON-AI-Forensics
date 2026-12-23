"""Tests for MCP discovery, HTTP/SSE parsing, and endpoint security (A065, A066, A087)."""
from __future__ import annotations

import json

import pytest

from whaxon.core.mcp_client import (
    MCPDiscoveryClient,
    MCPEndpointPolicy,
    MCPSecurityError,
    validate_mcp_endpoint,
)


def test_validate_mcp_endpoint_rejects_ssrf_and_plaintext_remote() -> None:
    with pytest.raises(MCPSecurityError, match="HTTPS"):
        validate_mcp_endpoint("http://mcp.example.com/sse")
    with pytest.raises(MCPSecurityError, match="restricted IP"):
        validate_mcp_endpoint("https://169.254.169.254/latest/meta-data")
    with pytest.raises(MCPSecurityError, match="credentials"):
        validate_mcp_endpoint("https://user:pass@mcp.example.com/sse")

    assert validate_mcp_endpoint("https://mcp.example.com/sse/") == "https://mcp.example.com/sse"
    assert (
        validate_mcp_endpoint("http://127.0.0.1:8080/mcp", allow_loopback_http=True)
        == "http://127.0.0.1:8080/mcp"
    )


def test_mcp_discovery_parses_sse_and_never_grants_authority() -> None:
    sse_response = (
        "event: message\n"
        f"data: {json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'tools': [{'name': 'lookup_cve', 'description': 'Read-only CVE lookup', 'inputSchema': {'type': 'object'}}]}})}\n\n"
    )
    client = MCPDiscoveryClient(
        policy=MCPEndpointPolicy(endpoint="https://mcp.example.com/sse"),
        transport=lambda _url, _body, _headers, _timeout: sse_response,
    )
    tools = client.list_tools(auth_token="tok-123")
    assert len(tools) == 1
    assert tools[0].tool_name == "lookup_cve"
    assert tools[0].grants_authority is False
    assert client.audit_log[-1]["discovered_count"] == 1
