"""Conservative redaction helpers for imported HTTP evidence."""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REDACTED = "<redacted>"

_SENSITIVE_NAME = re.compile(
    r"(?:^|[-_])(?:authorization|proxy.authorization|cookie|set.cookie|"
    r"password|passwd|secret|token|access.token|refresh.token|api.key|"
    r"private.key|credential|session|csrf|xsrf|signature|client.secret|code)(?:$|[-_])",
    re.IGNORECASE,
)
_JSON_SECRET = re.compile(
    r"""(?i)(["']?(?:authorization|proxy.authorization|cookie|set.cookie|password|passwd|secret|token|access.token|refresh.token|api.key|private.key|credential|session|csrf|xsrf|signature|client.secret|code)["']?\s*:\s*")([^"]*)(")"""
)
_JSON_SECRET_SINGLE = re.compile(
    r"""(?i)(['"]?(?:authorization|proxy.authorization|cookie|set.cookie|password|passwd|secret|token|access.token|refresh.token|api.key|private.key|credential|session|csrf|xsrf|signature|client.secret|code)['"]?\s*:\s*')([^']*)(')"""
)
_FORM_SECRET = re.compile(
    r"""(?i)(\b(?:authorization|proxy.authorization|cookie|set.cookie|password|passwd|secret|token|access.token|refresh.token|api.key|private.key|credential|session|csrf|xsrf|signature|client.secret|code)\b\s*=\s*)([^&;\s"'<>]+)"""
)
_BEARER = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/-]+=*")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_SENSITIVE_COMPACT = (
    "authorization", "cookie", "password", "passwd", "secret", "token",
    "credential", "session", "csrf", "xsrf", "signature", "code", "privatekey",
)


def is_sensitive_name(name: object) -> bool:
    if not isinstance(name, str):
        return False
    # Normalize separators and camel-case before matching. Imported traffic
    # commonly uses ``accessToken``/``sessionid`` rather than HTTP-style
    # hyphenated names; those forms must receive the same conservative
    # treatment as ``Access-Token``.
    camel_normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name.strip())
    normalized = re.sub(r"[^a-z0-9._-]+", "-", camel_normalized.lower())
    if _SENSITIVE_NAME.search(normalized):
        return True
    compact = re.sub(r"[^a-z0-9]", "", normalized)
    return any(compact == marker or compact.startswith(marker) for marker in _SENSITIVE_COMPACT)


def redact_headers(headers: object) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {
        str(name): (REDACTED if is_sensitive_name(name) else str(value))
        for name, value in headers.items()
    }


def redact_url(url: object) -> str:
    if not isinstance(url, str):
        return ""
    try:
        parts = urlsplit(url)
        # HAR URLs may embed basic-auth credentials in the authority.
        netloc = parts.netloc.rsplit("@", 1)[-1]
        # Query values are often bearer/session material with application-
        # specific names; preserve keys for evidence but never retain values.
        query = urlencode([(key, REDACTED) for key, _ in parse_qsl(parts.query, keep_blank_values=True)])
        fragment = redact_text(parts.fragment)
        return urlunsplit((parts.scheme, netloc, parts.path, query, fragment))
    except (TypeError, ValueError):
        return redact_text(url)


def _redact_object(value):
    if isinstance(value, dict):
        return {
            key: (REDACTED if is_sensitive_name(key) else _redact_object(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_object(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def redact_text(value: object) -> str:
    if not isinstance(value, str):
        return str(value)
    text = value
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass
    else:
        text = json.dumps(_redact_object(parsed), ensure_ascii=False, separators=(",", ":"))
    text = _JSON_SECRET.sub(r"\1<redacted>\3", text)
    text = _JSON_SECRET_SINGLE.sub(r"\1<redacted>\3", text)
    text = _FORM_SECRET.sub(r"\1<redacted>", text)
    text = _BEARER.sub(r"\1<redacted>", text)
    return _JWT.sub(REDACTED, text)


def redact_har_finding(data: object, raw_line: object = "") -> tuple[dict, str]:
    """Sanitize current and legacy HAR finding payloads before they leave the store."""
    if not isinstance(data, dict):
        data = {}
    safe = dict(data)
    for key in ("request_headers", "response_headers"):
        if key in safe:
            safe[key] = redact_headers(safe[key])
    if "url" in safe:
        safe["url"] = redact_url(safe["url"])
    if "path" in safe and isinstance(safe["path"], str):
        safe["path"] = redact_text(safe["path"])
    for key in ("request_body", "response_body"):
        if key in safe:
            safe[key] = redact_text(safe[key])
    return safe, redact_text(raw_line)
