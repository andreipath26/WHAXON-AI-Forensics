"""Browser-to-MCP discovery connector with fail-closed endpoint validation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from whaxon.core.mcp_client import MCPEndpointPolicy, MCPDiscoveryClient, MCPToolDescriptor


@dataclass
class BrowserMCPConnector:
    """Discover browser MCP tools without granting execution authority."""

    client: MCPDiscoveryClient

    @classmethod
    def from_endpoint(
        cls,
        endpoint: str,
        transport,
        *,
        allow_loopback_http: bool = False,
    ) -> "BrowserMCPConnector":
        return cls(MCPDiscoveryClient(
            policy=MCPEndpointPolicy(
                endpoint=endpoint,
                allow_loopback_http=allow_loopback_http,
            ),
            transport=transport,
        ))

    def discover(self, *, auth_token: str | None = None) -> list[MCPToolDescriptor]:
        return self.client.list_tools(auth_token=auth_token)

    def audit(self) -> list[dict[str, Any]]:
        return list(self.client.audit_log)
