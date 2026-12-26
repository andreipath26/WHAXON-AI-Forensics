"""Generic HMAC-signed webhook notification builder (A195)."""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from .mcp_client import validate_mcp_endpoint


def build_signed_webhook_request(
    *,
    webhook_url: str,
    event_type: str,
    payload: dict[str, Any],
    signing_secret: bytes,
    allow_loopback_http: bool = False,
) -> tuple[str, dict[str, str], bytes]:
    """Validate webhook URL and return (url, headers, signed_body)."""
    clean_url = validate_mcp_endpoint(webhook_url, allow_loopback_http=allow_loopback_http)
    body = json.dumps(
        {"event_type": event_type, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    sig = hmac.new(signing_secret, body, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Whaxon-Event": event_type,
        "X-Whaxon-Signature-256": f"sha256={sig}",
    }
    return clean_url, headers, body
