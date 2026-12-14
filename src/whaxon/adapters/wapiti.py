"""Wapiti adapter: typed CLI mapping and privacy-preserving report normalization.

Wapiti remains an external process. This module copies no Wapiti source code.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shlex
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ..core.findings import Finding
from .base import Adapter
from .registry import register

# These names map every documented Wapiti 3.3.x command-line option. Target,
# output-file, help/version, and update switches are represented as operations
# or controlled by WHAXON, never accepted as untyped extra arguments.
_OPTION_FLAGS = {
    "swagger": "--swagger", "data": "--data", "scope": "--scope",
    "modules": "-m", "level": "-l", "proxy": "-p", "tor": "--tor",
    "mitm_port": "--mitm-port", "headless": "--headless", "browser_login": "--browser-login", "wait": "--wait",
    "credentials": "-a", "auth_user": "--auth-user",
    "auth_password": "--auth-password", "auth_method": "--auth-method",
    "form_credentials": "--form-cred", "form_user": "--form-user",
    "form_password": "--form-password", "form_url": "--form-url",
    "form_data": "--form-data", "form_enctype": "--form-enctype",
    "form_script": "--form-script", "cookie_file": "-c",
    "side_file": "-sf", "cookie_value": "-C", "jwt": "--jwt",
    "drop_set_cookie": "--drop-set-cookie", "skip_crawl": "--skip-crawl",
    "resume_crawl": "--resume-crawl", "flush_attacks": "--flush-attacks",
    "flush_session": "--flush-session", "store_session": "--store-session",
    "store_config": "--store-config", "start": "-s", "exclude": "-x",
    "remove": "-r", "skip": "--skip", "depth": "-d",
    "max_links_per_page": "--max-links-per-page",
    "max_files_per_dir": "--max-files-per-dir",
    "max_scan_time": "--max-scan-time", "max_attack_time": "--max-attack-time",
    "max_parameters": "--max-parameters", "scan_force": "-S",
    "tasks": "--tasks", "external_endpoint": "--external-endpoint",
    "internal_endpoint": "--internal-endpoint", "endpoint": "--endpoint",
    "dns_endpoint": "--dns-endpoint", "timeout": "-t", "header": "-H",
    "user_agent": "-A", "verify_ssl": "--verify-ssl", "color": "--color",
    "verbose": "-v", "log": "--log", "format": "-f",
    "detailed_report": "-dr", "no_bugreport": "--no-bugreport",
    "cms": "--cms", "wapp_url": "--wapp-url", "wapp_dir": "--wapp-dir",
}
_BOOL_OPTIONS = {
    "tor", "drop_set_cookie", "skip_crawl", "resume_crawl", "flush_attacks",
    "flush_session", "color", "no_bugreport",
}
_REPEAT_OPTIONS = {"start", "exclude", "remove", "skip", "header"}
_PATH_OPTIONS = {"form_script", "cookie_file", "side_file", "store_session", "store_config", "log", "wapp_dir", "swagger"}
# Until Engine V2 has managed secret and artifact handles, these caller-provided
# values must not enter argv or be interpreted as filesystem paths by Wapiti.
_GATED_OPTIONS = frozenset({
    "data", "proxy", "browser_login", "credentials", "auth_user", "auth_password",
    "form_credentials", "form_user", "form_password", "form_url", "form_data",
    "form_script", "cookie_file", "side_file", "cookie_value", "jwt", "header",
    "store_session", "store_config", "log", "wapp_url", "wapp_dir", "swagger",
})
_CHOICES = {
    "scope": {"url", "page", "folder", "subdomain", "domain", "punk"},
    "headless": {"no", "hidden", "visible", "both"},
    "auth_method": {"basic", "digest", "ntlm"},
    "scan_force": {"paranoid", "sneaky", "polite", "normal", "aggressive", "insane"},
    "verify_ssl": {"0", "1"},
    "format": {"csv", "html", "json", "md", "txt", "xml"},
}

# Strict object schema: API/UI callers cannot smuggle undocumented switches.
WAPITI_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "operation": {"type": "string", "enum": ["scan", "help", "list_modules", "version", "update"]},
        "options": {"type": "object", "additionalProperties": False, "properties": {
            "swagger": {"type": "string"}, "data": {"type": "string"},
            "scope": {"type": "string", "enum": sorted(_CHOICES["scope"])},
            "modules": {"type": "string"}, "level": {"type": "integer", "minimum": 0, "maximum": 2},
            "proxy": {"type": "string"}, "tor": {"type": "boolean"},
            "mitm_port": {"type": "integer", "minimum": 1, "maximum": 65535},
            "headless": {"type": "string", "enum": sorted(_CHOICES["headless"])},
            "browser_login": {"oneOf": [{"type": "boolean"}, {"type": "string", "maxLength": 2048}]},
            "wait": {"type": "integer", "minimum": 0, "maximum": 600},
            "credentials": {"type": "string"}, "auth_user": {"type": "string"},
            "auth_password": {"type": "string"}, "auth_method": {"type": "string", "enum": sorted(_CHOICES["auth_method"])},
            "form_credentials": {"type": "string"}, "form_user": {"type": "string"},
            "form_password": {"type": "string"}, "form_url": {"type": "string"},
            "form_data": {"type": "string"}, "form_enctype": {"type": "string"},
            "form_script": {"type": "string"}, "cookie_file": {"type": "string"},
            "side_file": {"type": "string"}, "cookie_value": {"type": "string"},
            "jwt": {"type": "string"}, "drop_set_cookie": {"type": "boolean"},
            "skip_crawl": {"type": "boolean"}, "resume_crawl": {"type": "boolean"},
            "flush_attacks": {"type": "boolean"}, "flush_session": {"type": "boolean"},
            "store_session": {"type": "string"}, "store_config": {"type": "string"},
            "start": {"type": "array", "items": {"type": "string"}, "maxItems": 256},
            "exclude": {"type": "array", "items": {"type": "string"}, "maxItems": 256},
            "remove": {"type": "array", "items": {"type": "string"}, "maxItems": 256},
            "skip": {"type": "array", "items": {"type": "string"}, "maxItems": 256},
            "depth": {"type": "integer", "minimum": 0, "maximum": 100},
            "max_links_per_page": {"type": "integer", "minimum": 1, "maximum": 100000},
            "max_files_per_dir": {"type": "integer", "minimum": 1, "maximum": 100000},
            "max_scan_time": {"type": "integer", "minimum": 1, "maximum": 86400},
            "max_attack_time": {"type": "integer", "minimum": 1, "maximum": 86400},
            "max_parameters": {"type": "integer", "minimum": 1, "maximum": 100000},
            "scan_force": {"type": "string", "enum": sorted(_CHOICES["scan_force"])},
            "tasks": {"type": "integer", "minimum": 1, "maximum": 64},
            "external_endpoint": {"type": "string"}, "internal_endpoint": {"type": "string"},
            "endpoint": {"type": "string"}, "dns_endpoint": {"type": "string"},
            "timeout": {"type": "integer", "minimum": 1, "maximum": 600},
            "header": {"type": "array", "items": {"type": "string"}, "maxItems": 128},
            "user_agent": {"type": "string"},
            "verify_ssl": {"type": "string", "enum": ["0", "1"]},
            "color": {"type": "boolean"}, "verbose": {"type": "integer", "minimum": 0, "maximum": 2},
            "log": {"type": "string"}, "format": {"type": "string", "enum": sorted(_CHOICES["format"])},
            "detailed_report": {"type": "integer", "minimum": 0, "maximum": 2},
            "no_bugreport": {"type": "boolean"}, "cms": {"type": "string"},
            "wapp_url": {"type": "string"}, "wapp_dir": {"type": "string"},
        }},
    },
    "required": ["operation"],
    "additionalProperties": False,
}

def build_wapiti_args(inputs: dict[str, Any], *, target: str | None = None, updater_dir: str | None = None) -> str:
    """Convert validated WHAXON inputs to argv without a shell or raw command."""
    if not isinstance(inputs, dict) or set(inputs) - {"operation", "options"}:
        raise ValueError("unexpected Wapiti task inputs")
    operation = inputs.get("operation", "scan")
    if operation not in {"scan", "help", "list_modules", "version", "update"}:
        raise ValueError("unsupported Wapiti operation")
    options = inputs.get("options", {})
    if not isinstance(options, dict) or set(options) - set(_OPTION_FLAGS):
        raise ValueError("unknown Wapiti option")
    if operation == "update":
        if options:
            raise ValueError("Wapiti update is bound to the approved task URL and configured private data directory")
        if not isinstance(target, str) or not target.startswith(("http://", "https://")):
            raise ValueError("Wapiti update requires an approved HTTP(S) task URL")
        if not isinstance(updater_dir, str) or not updater_dir:
            raise ValueError("Wapiti update requires WHAXON_WAPITI_DATA_DIR")
        return shlex.join(["--update", "--wapp-url", target, "--wapp-dir", updater_dir])
    if operation != "scan" and options:
        raise ValueError("Wapiti utility operations do not accept scan options")
    gated = sorted(set(options) & _GATED_OPTIONS)
    if gated:
        raise ValueError(
            "Wapiti options require WHAXON-managed secret/artifact references; "
            "currently disabled: " + ", ".join(gated)
        )
    args: list[str] = []
    if operation == "help":
        args.append("--help")
    elif operation == "list_modules":
        args.append("--list-modules")
    elif operation == "version":
        args.append("--version")
    for name, value in options.items():
        flag = _OPTION_FLAGS[name]
        if name in _BOOL_OPTIONS:
            if value:
                args.append(flag)
            continue
        if name in _REPEAT_OPTIONS:
            values = value if isinstance(value, list) else [value]
            for item in values:
                args.extend((flag, _safe_value(item, name)))
            continue
        args.extend((flag, _safe_value(value, name)))
    return shlex.join(args)

def _safe_value(value: Any, name: str) -> str:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Wapiti {name} requires a typed value")
    text = str(value)
    if not text or "\x00" in text or "\r" in text or "\n" in text:
        raise ValueError(f"Wapiti {name} contains an invalid value")
    if name in _CHOICES and text not in _CHOICES[name]:
        raise ValueError(f"unsupported Wapiti {name}")
    return text

def _safe_record(record: dict[str, Any], category: str) -> dict[str, Any]:
    # Deliberately omit raw HTTP requests/responses, cookie values, curl
    # commands and detailed proof that may carry authentication material.
    allowed = ("method", "path", "info", "level", "parameter", "referer", "module", "wstg")
    return {key: record[key] for key in allowed if key in record and isinstance(record[key], (str, int, float, bool, type(None)))} | {"category": category}

def _severity(record: dict[str, Any]) -> str:
    value = record.get("level", "info")
    try:
        level = int(value)
    except (TypeError, ValueError):
        return str(value).lower() if str(value).lower() in {"info", "low", "medium", "high", "critical"} else "info"
    return {4: "critical", 3: "high", 2: "medium", 1: "low"}.get(level, "info")

def _normalize_record(row: dict[str, Any]) -> dict[str, Any]:
    aliases = {"severity": "level", "risk": "level", "url": "path", "uri": "path",
               "vulnerability": "info", "name": "info", "description": "info",
               "type": "category", "finding": "info"}
    out = {}
    for key, value in row.items():
        normalized = re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")
        out[aliases.get(normalized, normalized)] = value
    return out


def _csv_records(text: str) -> list[tuple[str, dict[str, Any]]]:
    records = []
    for row in csv.DictReader(io.StringIO(text)):
        normalized = _normalize_record(row)
        category = str(normalized.pop("category", "vulnerabilities")).lower()
        if category not in {"vulnerabilities", "anomalies", "additionals", "infos"}:
            category = "vulnerabilities"
        records.append((category, normalized))
    return records


class _TableRows(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "tr":
            self._row = []
        elif tag.lower() in {"td", "th"} and self._row is not None:
            self._cell = []
    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
    def handle_endtag(self, tag):
        if tag.lower() in {"td", "th"} and self._row is not None and self._cell is not None:
            self._row.append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        elif tag.lower() == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def _rows_to_records(rows: list[list[str]]) -> list[tuple[str, dict[str, Any]]]:
    if len(rows) < 2:
        return []
    headers = [re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_") for h in rows[0]]
    out = []
    for cells in rows[1:]:
        if len(cells) != len(headers):
            continue
        row = _normalize_record(dict(zip(headers, cells, strict=False)))
        category = str(row.pop("category", "vulnerabilities")).lower()
        if category not in {"vulnerabilities", "anomalies", "additionals", "infos"}:
            category = "vulnerabilities"
        out.append((category, row))
    return out


def _html_records(text: str) -> list[tuple[str, dict[str, Any]]]:
    parser = _TableRows()
    parser.feed(text[:16 * 1024 * 1024])
    return _rows_to_records(parser.rows)


def _markdown_tables(text: str) -> str:
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                continue
            rows.append(",".join('"' + cell.replace('"', '""') + '"' for cell in cells))
    return "\n".join(rows)


def _text_records(text: str) -> list[tuple[str, dict[str, Any]]]:
    records, block = [], {}
    for line in text.splitlines()[:100000]:
        match = re.match(r"^\s*([^:]{1,64}):\s*(.{1,2000})\s*$", line)
        if match:
            key = re.sub(r"[^a-z0-9]+", "_", match.group(1).lower()).strip("_")
            if key in {"severity", "level", "method", "path", "url", "info", "vulnerability", "parameter", "module", "referer", "wstg"}:
                block[key] = match.group(2)
        elif not line.strip() and block:
            records.append(("vulnerabilities", _normalize_record(block)))
            block = {}
    if block:
        records.append(("vulnerabilities", _normalize_record(block)))
    return records


WAPITI_GETCOOKIE_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "auth_user": {"type": "string"}, "auth_password": {"type": "string"},
        "auth_method": {"type": "string", "enum": ["basic", "digest", "ntlm"]},
        "credentials": {"type": "string"}, "form_data": {"type": "string"},
        "form_enctype": {"type": "string"}, "proxy": {"type": "string"},
        "tor": {"type": "boolean"}, "headless": {"type": "string", "enum": ["no", "hidden", "visible"]},
        "header": {"type": "array", "items": {"type": "string"}, "maxItems": 128},
        "user_agent": {"type": "string"},
    },
    "additionalProperties": False,
}


def build_wapiti_getcookie_args(inputs: dict[str, Any]) -> str:
    flags = {"auth_user": "--auth-user", "auth_password": "--auth-password",
             "auth_method": "--auth-method", "credentials": "-a",
             "form_data": "--form-data", "form_enctype": "--form-enctype",
             "proxy": "-p", "headless": "--headless", "user_agent": "-A"}
    gated = sorted(set(inputs) & {"auth_user", "auth_password", "credentials", "form_data", "proxy", "header"})
    if gated:
        raise ValueError(
            "wapiti-getcookie options require WHAXON-managed secret/artifact references; "
            "currently disabled: " + ", ".join(gated)
        )
    if not isinstance(inputs, dict) or set(inputs) - (set(flags) | {"tor", "header"}):
        raise ValueError("unexpected wapiti-getcookie input")
    args = []
    for key, value in inputs.items():
        if key == "tor":
            if value:
                args.append("--tor")
        elif key == "header":
            if not isinstance(value, list):
                raise ValueError("header must be a list")
            for item in value:
                args.extend(("-H", _safe_value(item, key)))
        elif key in flags:
            args.extend((flags[key], _safe_value(value, key)))
    return shlex.join(args)


class WapitiGetcookieAdapter(Adapter):
    tool_id = "wapiti_getcookie"
    def parse(self, lines, ctx=None):
        ctx = ctx or {}
        path, handler = ctx.get("outfile"), ctx.get("outfile_handler")
        if not isinstance(path, str) or not callable(handler):
            return []
        try:
            raw = Path(path).read_bytes()
            if not raw or len(raw) > 4 * 1024 * 1024:
                return []
            cookies = json.loads(raw.decode("utf-8"))
            if not isinstance(cookies, (dict, list)):
                return []
            artifact = handler(raw)
            count = len(cookies) if isinstance(cookies, list) else len(cookies.get("cookies", cookies))
            return [Finding(
                kind="observation", severity="info", source="wapiti_getcookie",
                data={"cookie_count": count, "artifact_id": artifact.get("artifact_id"),
                      "ciphertext_sha256": artifact.get("ciphertext_sha256"), "encrypted": True},
                raw_line=f"Encrypted Wapiti cookie artifact captured ({count} entries).",
                remediation="Retrieve this cookie artifact only through the approved WHAXON evidence workflow.",
                impact="Authentication cookies are encrypted as sensitive evidence and excluded from logs.",
            )]
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return []


class WapitiAdapter(Adapter):
    tool_id = "wapiti"

    def parse(self, lines, ctx=None):
        ctx = ctx or {}
        path = ctx.get("outfile")
        if not isinstance(path, str) or not path:
            return []
        try:
            raw = Path(path).read_bytes()
        except OSError:
            return []
        if len(raw) > 16 * 1024 * 1024:
            return []
        fmt = "json"
        argv = ctx.get("argv", [])
        for i, token in enumerate(argv):
            if token in {"-f", "--format"} and i + 1 < len(argv):
                fmt = str(argv[i + 1]).lower()
        try:
            if fmt == "csv":
                records = _csv_records(raw.decode("utf-8-sig"))
            elif fmt == "json":
                payload = json.loads(raw.decode("utf-8"))
                records = []
                if isinstance(payload, dict):
                    for key in ("vulnerabilities", "anomalies", "additionals", "infos"):
                        values = payload.get(key, [])
                        if isinstance(values, dict):
                            records.extend((key, row) for rows in values.values() if isinstance(rows, list) for row in rows if isinstance(row, dict))
                        elif isinstance(values, list):
                            records.extend((key, row) for row in values if isinstance(row, dict))
            elif fmt == "xml":
                root = ET.fromstring(raw)
                records = []
                for node in root.iter():
                    if node.tag.rsplit("}", 1)[-1].lower() in {"vulnerability", "anomaly", "additional", "info"}:
                        records.append((node.tag.rsplit("}", 1)[-1].lower() + "s", dict(node.attrib) | {child.tag.rsplit("}", 1)[-1]: child.text or "" for child in list(node)}))
            elif fmt == "html":
                records = _html_records(raw.decode("utf-8", errors="replace"))
            elif fmt == "md":
                records = _csv_records(_markdown_tables(raw.decode("utf-8", errors="replace")))
            elif fmt == "txt":
                records = _text_records(raw.decode("utf-8", errors="replace"))
            else:
                return []
        except (UnicodeDecodeError, json.JSONDecodeError, ET.ParseError, TypeError):
            return []
        findings = []
        for category, row in records[:10000]:
            safe = _safe_record(row, category)
            summary = "Wapiti {}: {}".format(category, str(safe.get("info", "observation"))[:500])
            findings.append(Finding(
                kind="vulnerability" if category == "vulnerabilities" else "observation",
                severity=_severity(row),
                source="wapiti",
                data=safe,
                raw_line=summary[:1000],
                remediation="Review the Wapiti observation and verify it independently before remediation.",
                impact="Wapiti reported this candidate; the report is not independent confirmation.",
            ))
        return findings

register(WapitiAdapter())
register(WapitiGetcookieAdapter())
