"""Enterprise messaging integrations (A196): Slack Block Kit and MS Teams Adaptive Card."""
from __future__ import annotations

from .mcp_client import validate_mcp_endpoint


def build_slack_payload(*, webhook_url: str, title: str, summary: str, severity: str) -> tuple[str, dict[str, object]]:
    clean_url = validate_mcp_endpoint(webhook_url)
    payload: dict[str, object] = {
        "blocks": [
            {"type": "header", "text": {"type": "plain_text", "text": f"[{severity.upper()}] {title[:120]}"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": summary[:2500]}},
        ]
    }
    return clean_url, payload


def build_teams_payload(*, webhook_url: str, title: str, summary: str, severity: str) -> tuple[str, dict[str, object]]:
    clean_url = validate_mcp_endpoint(webhook_url)
    payload: dict[str, object] = {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": f"[{severity.upper()}] {title[:120]}"},
                        {"type": "TextBlock", "wrap": True, "text": summary[:2500]},
                    ],
                },
            }
        ],
    }
    return clean_url, payload
