"""MCP server discovery (A065), HTTP/SSE connectivity (A066), and endpoint security (A087).

MCP server metadata never grants execution authority. All remote endpoints
must pass fail-closed origin, SSRF, and transport validation before any
discovery or tool-listing request is issued.
"""
from __future__ import annotations

import ipaddress
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit


class MCPSecurityError(ValueError):
    """Raised when an MCP endpoint or payload violates security policy."""


@dataclass(frozen=True)
class MCPEndpointPolicy:
    endpoint: str
    allow_loopback_http: bool = False
    allow_private_ips: bool = False
    timeout_seconds: float = 15.0
    max_response_bytes: int = 2 * 1024 * 1024


@dataclass(frozen=True)
class MCPToolDescriptor:
    server_name: str
    tool_name: str
    description: str
    input_schema: dict[str, Any]
    grants_authority: bool = False


def validate_mcp_endpoint(
    url: str,
    *,
    allow_loopback_http: bool = False,
    allow_private_ips: bool = False,
) -> str:
    """Validate an MCP HTTP/SSE endpoint against origin and SSRF rules (A087)."""
    if not isinstance(url, str) or not url or url != url.strip():
        raise MCPSecurityError("MCP endpoint must be a non-empty URL")
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.hostname
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise MCPSecurityError("MCP endpoint must be a clean HTTP(S) URL without credentials")

    hostname = parsed.hostname
    is_loopback = hostname.casefold() == "localhost"
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None
    if ip is not None:
        is_loopback = ip.is_loopback
        if not allow_private_ips and not is_loopback and (
            ip.is_private or ip.is_link_local or ip.is_multicast or ip.is_reserved
        ):
            raise MCPSecurityError(f"MCP endpoint targets restricted IP range: {hostname}")

    if parsed.scheme == "http":
        if not (allow_loopback_http and is_loopback):
            raise MCPSecurityError("non-loopback MCP endpoints must use HTTPS")

    return url.rstrip("/")


def parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    """Parse SSE `data:` frames into decoded JSON payloads."""
    events: list[dict[str, Any]] = []
    data_lines: list[str] = []
    for line in raw_text.splitlines():
        if not line.strip():
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines.clear()
                if payload != "[DONE]":
                    events.append(json.loads(payload))
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        payload = "\n".join(data_lines)
        if payload != "[DONE]":
            events.append(json.loads(payload))
    return events


@dataclass
class MCPDiscoveryClient:
    """Bounded MCP discovery client over HTTP/SSE JSON-RPC (A065, A066)."""

    policy: MCPEndpointPolicy
    transport: Callable[[str, dict[str, Any], dict[str, str], float], str]
    audit_log: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.endpoint = validate_mcp_endpoint(
            self.policy.endpoint,
            allow_loopback_http=self.policy.allow_loopback_http,
            allow_private_ips=self.policy.allow_private_ips,
        )

    def list_tools(self, *, auth_token: str | None = None) -> list[MCPToolDescriptor]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        request_body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        raw = self.transport(self.endpoint, request_body, headers, self.policy.timeout_seconds)
        if len(raw.encode("utf-8")) > self.policy.max_response_bytes:
            raise MCPSecurityError("MCP discovery response exceeded size limit")

        if raw.lstrip().startswith("data:") or "\ndata:" in raw:
            frames = parse_sse_events(raw)
            payload = frames[-1] if frames else {}
        else:
            payload = json.loads(raw)

        result = payload.get("result", {})
        tools_raw = result.get("tools", []) if isinstance(result, dict) else []
        descriptors = [
            MCPToolDescriptor(
                server_name=self.endpoint,
                tool_name=str(item.get("name", "")),
                description=str(item.get("description", "")),
                input_schema=dict(item.get("inputSchema") or {}),
                grants_authority=False,
            )
            for item in tools_raw
            if isinstance(item, dict) and item.get("name")
        ]
        self.audit_log.append({
            "endpoint": self.endpoint,
            "method": "tools/list",
            "discovered_count": len(descriptors),
        })
        return descriptors
