from __future__ import annotations

import json

import pytest

from whaxon.core.browser_mcp import BrowserMCPConnector
from whaxon.core.mcp_client import MCPSecurityError


def test_browser_mcp_connector_discovers_tools_and_audits() -> None:
    def transport(endpoint, body, headers, timeout):
        assert endpoint == "https://browser.example.test"
        return json.dumps({"result": {"tools": [{"name": "screenshot", "description": "capture", "inputSchema": {}}]}})

    connector = BrowserMCPConnector.from_endpoint("https://browser.example.test", transport)
    tools = connector.discover()
    assert tools[0].tool_name == "screenshot"
    assert connector.audit()[0]["method"] == "tools/list"


def test_browser_mcp_connector_rejects_insecure_endpoint() -> None:
    with pytest.raises(MCPSecurityError):
        BrowserMCPConnector.from_endpoint("http://browser.example.test", lambda *_: "{}")
