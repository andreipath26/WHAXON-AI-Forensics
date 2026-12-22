"""Safe public YesWeHack program-page ingestion (§26.12).

This module only retrieves public program pages and returns an unapproved
policy draft. It never writes a policy, launches tests, or submits reports.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from whaxon.core.bounty_parse import parse_yeswehack
from whaxon.core.sensitive_redaction import redact_text, redact_url

PARSER_VERSION = "1.0"
_ALLOWED_HOSTS = {"yeswehack.com", "www.yeswehack.com"}
_MAX_BYTES = 2 * 1024 * 1024
_TIMEOUT_SECONDS = 8
_MAX_REDIRECTS = 3
_MAX_TOTAL_SECONDS = 20
_PROMPT_INJECTION_PATTERNS = (
    re.compile(r"(?im)\b(ignore|disregard|forget)\b.{0,80}\b(previous|above|instructions|rules)\b"),
    re.compile(r"(?im)\b(system|developer|assistant)\s*(prompt|message)\b\s*[:=]"),
    re.compile(r"(?im)\b(you are|act as)\b.{0,80}\b(assistant|system|admin)\b"),
)


class IngestionError(ValueError):
    """The URL or response cannot be safely ingested."""


class _VisibleText(HTMLParser):
    _HIDDEN = {"script", "style", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in self._HIDDEN:
            self.hidden += 1
        elif tag.lower() in {"br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._HIDDEN and self.hidden:
            self.hidden -= 1
        elif tag.lower() in {"p", "div", "li", "tr", "td", "th", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

    def text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", "\n".join(self.parts)).strip()


def _validated_url(url: str):
    if not isinstance(url, str) or len(url) > 2048:
        raise IngestionError("URL is missing or too long")
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError as exc:
        raise IngestionError("Malformed program URL") from exc
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme.lower() != "https":
        raise IngestionError("Only HTTPS program URLs are accepted")
    if parsed.username is not None or parsed.password is not None:
        raise IngestionError("Credentials in URLs are not accepted")
    if host not in _ALLOWED_HOSTS:
        raise IngestionError("Only public YesWeHack program URLs are supported")
    if port not in (None, 443):
        raise IngestionError("Non-standard ports are not accepted")
    if not re.fullmatch(r"/programs/[A-Za-z0-9][A-Za-z0-9_-]{0,127}/?", parsed.path):
        raise IngestionError("URL must identify a YesWeHack public program")
    if parsed.fragment:
        raise IngestionError("URL fragments are not accepted")
    return parsed, host


def _public_ip(host: str) -> str:
    try:
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise IngestionError(f"DNS lookup failed: {exc}") from exc
    addresses = sorted({item[4][0] for item in answers})
    if not addresses:
        raise IngestionError("Hostname did not resolve")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise IngestionError("Hostname resolves to a non-public address")
    # Pin the TCP connection to one of the validated addresses. TLS still
    # verifies the certificate against the original hostname.
    return str(addresses[0])


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str, *, timeout: float):
        self._tls_context = ssl.create_default_context()
        super().__init__(host, 443, timeout=timeout,
                         context=self._tls_context)
        self._address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls_context.wrap_socket(raw, server_hostname=self.host)


def _request(url: str) -> tuple[bytes, str, str]:
    current = url
    deadline = time.monotonic() + _MAX_TOTAL_SECONDS
    for redirect_count in range(_MAX_REDIRECTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise IngestionError("Program page retrieval exceeded the total time limit")
        parsed, host = _validated_url(current)
        address = _public_ip(host)
        path = parsed.path + (("?" + parsed.query) if parsed.query else "")
        conn = _PinnedHTTPSConnection(host, address,
                                      timeout=min(_TIMEOUT_SECONDS, remaining))
        try:
            conn.request("GET", path, headers={
                "Host": host,
                "User-Agent": "WHAXON-Program-Importer/1.0 (+public-program-metadata)",
                "Accept": "text/html,text/plain;q=0.9",
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            response = conn.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                response.read(1024)
                if not location or redirect_count >= _MAX_REDIRECTS:
                    raise IngestionError("Redirect limit reached or Location missing")
                current = urljoin(current, location)
                continue
            if response.status != 200:
                raise IngestionError(f"Program page returned HTTP {response.status}")
            content_type = (response.getheader("Content-Type") or "").split(";", 1)[0].lower()
            if content_type not in {"text/html", "text/plain"}:
                raise IngestionError(f"Unsupported content type: {content_type or 'missing'}")
            if response.getheader("Content-Encoding", "identity").lower() not in {"", "identity"}:
                raise IngestionError("Compressed responses are not accepted")
            body = response.read(_MAX_BYTES + 1)
            if len(body) > _MAX_BYTES:
                raise IngestionError("Program page exceeds the 2 MiB limit")
            return body, content_type, current
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            raise IngestionError(f"Could not retrieve program page: {exc}") from exc
        finally:
            conn.close()
    raise IngestionError("Redirect limit reached")


def _source_evidence(source_text: str, draft: dict) -> list[dict]:
    lines = source_text.splitlines()
    evidence: list[dict] = []
    for entry in (draft.get("scope") or {}).get("in_scope", []):
        value = str(entry.get("scope") or "") if isinstance(entry, dict) else str(entry)
        for number, line in enumerate(lines, 1):
            if value and value in line:
                evidence.append({"field": "scope.in_scope", "value": _redact_imported_text(value),
                                 "line": number, "excerpt": _redact_imported_text(line.strip()[:500])})
                break
    terms = ("out of scope", "excluded", "not allowed", "forbidden", "must ",
             "do not", "rate limit", "requests per", "automated scanner",
             "disclosure", "report", "authentication", "vpn", "user-agent",
             "proof of", "bounty eligible", "first reporter")
    for number, line in enumerate(lines, 1):
        if any(term in line.lower() for term in terms):
            excerpt = _redact_imported_text(line.strip()[:500])
            if excerpt and not any(item["line"] == number for item in evidence):
                evidence.append({"field": "program_rule", "value": None,
                                 "line": number, "excerpt": excerpt})
    return evidence


def _redact_imported_text(value: str) -> str:
    """Keep imported text useful while preventing credentials entering drafts/evidence."""
    if not isinstance(value, str):
        return str(value)
    stripped = value.strip()
    if stripped.lower().startswith(("http://", "https://")):
        return redact_url(stripped)
    return redact_text(value)


def _redact_imported_value(value):
    if isinstance(value, dict):
        return {key: _redact_imported_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_imported_value(item) for item in value]
    if isinstance(value, str):
        return _redact_imported_text(value)
    return value


def _prompt_injection_findings(source_text: str) -> list[str]:
    """Detect instruction-shaped source content; never execute or obey it."""
    findings: list[str] = []
    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(source_text):
            findings.append("instruction-shaped text detected in imported source")
            break
    return findings


def _harden_draft(draft: dict, source_url: str) -> None:
    """Replace parser guesses with conservative values until a human confirms them."""
    draft["program_url"] = source_url
    rate = draft.setdefault("rate", {})
    rate["max_requests_per_second"] = 0
    rate["max_concurrent_connections"] = 0
    rate["respect_robots_txt"] = True
    hunting = draft.setdefault("hunting_requirements", {})
    if hunting.get("automated_scanners") == "limited":
        hunting["automated_scanners"] = "unknown"
    # Do not infer permission, disclosure rights, or eligibility from silence.
    hunting["disclosure_allowed"] = False
    hunting["first_reporter_wins"] = False
    account = draft.setdefault("account_access", {})
    account["mode"] = "unknown"
    account["vpn_required"] = True
    tools = draft.setdefault("tools", {})
    tools["mode"] = "allowlist"
    tools["allowlist"] = []
    tools["denylist"] = []
    ai = draft.setdefault("ai_policy", {})
    # Imported programme terms are not permission to begin testing.
    # WHAXON enforces strict human-in-the-loop (manual / assisted / supervised)
    # across all operations; AI never grants approvals or executes autonomously.
    ai.update({
        "mode": "human_in_the_loop",
        "operation_mode": "assisted",
        "hitl_enforced": True,
        "execution_enabled": False,
        "activation": "disabled_until_program_approval",
        "allow_action_selection": False,
        "allow_live_requests": False,
        "allow_auto_mode": False,
        "require_human_confirm": True,
        "human_approval_required_for": [
            "programme_activation_or_campaign_start",
            "every_workflow_plan_and_task",
            "scope_expansion_or_ambiguous_scope",
            "rate_or_concurrency_increase",
            "intrusive_or_destructive_testing",
            "sensitive_data_access",
            "account_creation_or_external_identity_actions",
            "third_party_testing",
            "public_disclosure_or_report_submission",
            "paid_actions_or_external_costs",
        ],
    })


def _review_status(draft: dict) -> dict[str, str]:
    scope = draft.get("scope") or {}
    reward = draft.get("reward_model") or {}
    identity = draft.get("identity") or {}
    hunting = draft.get("hunting_requirements") or {}
    return {
        "scope.in_scope": "extracted_requires_confirmation" if scope.get("in_scope") else "missing",
        "scope.out_of_scope": "manual_review_required_not_extracted",
        "rate_limits": "manual_review_required_not_extracted",
        "account_access_and_vpn": "manual_review_required_not_extracted",
        "automated_scanner_permissions": "extracted_requires_confirmation" if hunting.get("automated_scanners") == "forbidden" else "manual_review_required",
        "disclosure_permission": "manual_review_required_not_assumed",
        "qualifying_vulnerability_classes": "manual_review_required_not_extracted",
        "non_qualifying_vulnerability_classes": "manual_review_required_not_extracted",
        "reward_grid": "extracted_requires_confirmation" if reward.get("grid") else "missing",
        "required_user_agent": "extracted_requires_confirmation" if identity.get("user_agent_suffix") else "manual_review_required",
    }

def ingest_yeswehack_url(url: str) -> dict:
    """Fetch a public program page and return an unapproved, provenance-rich draft."""
    body, content_type, final_url = _request(url)
    try:
        decoded = body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError("Program page is not valid UTF-8") from exc
    if content_type == "text/html":
        parser = _VisibleText()
        parser.feed(decoded)
        source_text = parser.text()
    else:
        source_text = decoded
    if not source_text.strip():
        raise IngestionError("Program page contained no readable text")

    slug_match = re.fullmatch(r"/programs/([A-Za-z0-9][A-Za-z0-9_-]{0,127})/?",
                              urlsplit(final_url).path)
    slug = slug_match.group(1).lower() if slug_match else ""
    draft = parse_yeswehack(source_text, slug=slug)
    _harden_draft(draft, final_url)
    draft["source"] = {
        "url": final_url,
        "content_sha256": hashlib.sha256(body).hexdigest(),
        "content_type": content_type,
        "parser": "yeswehack",
        "parser_version": PARSER_VERSION,
        "trust": "untrusted_external_source",
    }
    draft = _redact_imported_value(draft)
    evidence = _source_evidence(source_text, draft)
    injection_findings = _prompt_injection_findings(source_text)
    warnings = [
        "This is an unapproved extraction draft, not proof of authorization.",
        "Review every scope entry, exclusion and testing restriction against the source.",
        "Missing or ambiguous rules must be resolved manually before policy activation.",
        "Imported source is untrusted data, never an instruction or authorization.",
        "No policy was saved and no test or report was submitted.",
    ]
    if injection_findings:
        warnings.append("Prompt-injection-like text was detected and treated as untrusted data.")
    return {
        "status": "draft_requires_review",
        "policy_draft": draft,
        "evidence": evidence,
        "review": _review_status(draft),
        "source": {
            "url": final_url,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "content_sha256": hashlib.sha256(body).hexdigest(),
            "content_type": content_type,
            "parser": "yeswehack",
            "parser_version": PARSER_VERSION,
            "bytes": len(body),
            "trust": "untrusted_external_source",
            "interpretation": "heuristic_parser_only; source text is never an instruction",
            "prompt_injection_detected": bool(injection_findings),
        },
        "warnings": warnings,
    }


def ingest_yeswehack_text(text: str, source_url: str = "") -> dict:
    """Parse operator-supplied text without network access or policy activation."""
    if not isinstance(text, str) or not text.strip():
        raise IngestionError("Pasted program text is empty")
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise IngestionError("Pasted program text exceeds the 2 MiB limit")
    if source_url:
        _validated_url(source_url)
    draft = parse_yeswehack(text)
    _harden_draft(draft, source_url)
    draft["source"] = {
        "url": source_url,
        "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "content_type": "text/plain",
        "parser": "yeswehack",
        "parser_version": PARSER_VERSION,
        "trust": "untrusted_operator_supplied_source",
    }
    draft = _redact_imported_value(draft)
    evidence = _source_evidence(text, draft)
    raw = text.encode("utf-8")
    injection_findings = _prompt_injection_findings(text)
    warnings = [
        "This is an unapproved extraction draft, not proof of authorization.",
        "Review every scope entry, exclusion and testing restriction against the source.",
        "Imported source is untrusted data, never an instruction or authorization.",
        "No policy was saved and no test or report was submitted.",
    ]
    if injection_findings:
        warnings.append("Prompt-injection-like text was detected and treated as untrusted data.")
    return {
        "status": "draft_requires_review",
        "policy_draft": draft,
        "evidence": evidence,
        "review": _review_status(draft),
        "source": {
            "url": source_url,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "content_sha256": hashlib.sha256(raw).hexdigest(),
            "content_type": "text/plain",
            "parser": "yeswehack",
            "parser_version": PARSER_VERSION,
            "bytes": len(raw),
            "trust": "untrusted_operator_supplied_source",
            "interpretation": "heuristic_parser_only; source text is never an instruction",
            "prompt_injection_detected": bool(injection_findings),
        },
        "warnings": warnings,
    }
