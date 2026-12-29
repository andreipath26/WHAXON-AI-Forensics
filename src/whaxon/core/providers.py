"""Bridge WHAXON's real catalog tools and adapters into Engine v2 capabilities."""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import multiprocessing
import os
import re
import shlex
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import urlsplit

from .capabilities import (
    CapabilityManifest,
    CapabilityRegistry,
    CapabilityRequirements,
    CapabilityResolution,
    CapabilityUnavailable,
)
from .json_schema import SchemaContractError, validate_instance
from .provider_execution import (
    SEMANTIC_OPERATION_TO_TOOL,
)
from .provider_execution import provider_execution_job_id as _provider_execution_job_id
from .workflow import WorkflowTask


def _finding_verification_process(connection, payload_dir, finding_data, target_url, revalidate):
    """Run urllib validation in a killable child process.

    Request authorization stays in the parent over the pipe. Killing this worker
    closes a blocked socket and prevents it from outliving the scheduler fence.
    """
    try:
        from .findings import Finding
        from .validator import Validator

        finding = Finding(
            kind=finding_data["kind"], severity=finding_data["severity"],
            source=finding_data["source"], data=finding_data["data"],
            raw_line=finding_data["raw_line"],
            remediation=finding_data.get("remediation", ""),
            impact=finding_data.get("impact", ""), cvss=finding_data.get("cvss"),
            cwe=finding_data.get("cwe", ""),
            references=tuple(finding_data.get("references") or ()),
            lookup_hint=finding_data.get("lookup_hint", ""),
            request_context=finding_data.get("request_context", {}),
        )

        def authorize(url):
            connection.send(("authorize", url))
            return connection.recv() == ("authorized", True)

        validator = Validator(Path(payload_dir), authorize_request=authorize)
        if revalidate:
            status, reason = validator.revalidate(finding, target_url=target_url)
        else:
            status, reason = validator.validate(finding, target_url=target_url)
        connection.send(("result", status, str(reason)[:2000]))
    except BaseException as exc:
        try:
            connection.send(("error", type(exc).__name__, str(exc)[:1000]))
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        connection.close()


async def _stop_validation_process(process):
    """Terminate, then force-kill, a verifier process that did not exit promptly."""
    if process.is_alive():
        process.terminate()
        await asyncio.shield(asyncio.to_thread(process.join, 0.5))
    if process.is_alive():
        process.kill()
        await asyncio.shield(asyncio.to_thread(process.join, 1.0))
    else:
        await asyncio.shield(asyncio.to_thread(process.join, 0.5))

# Conservative target formats supported by the actual packaged argv templates.
# These are declarations, not authorization or proof of verified execution.
_CATALOG_TARGETS = {
    "nmap": ("hostname", "ip"),
    "wapiti": ("url",),
    "wapiti_getcookie": ("url",),
    "nikto": ("hostname", "ip", "url"),
    "gobuster": ("hostname", "ip"),
    "ffuf": ("url",),
    "nuclei": ("url",),
    "wpscan": ("url",),
    "sqlmap": ("url",),
    "commix": ("url",),
    "whatweb": ("url",),
    "whois": ("hostname", "ip"),
    "dig": ("hostname",),
    "theharvester": ("hostname",),
    "dnsrecon": ("hostname",),
    "arjun": ("url",),
    "netexec": ("hostname", "ip"),
    "hydra": ("hostname", "ip"),
    "echo": ("hostname", "ip", "url"),
}
# These catalog tools connect to the assessed target directly. Their
# supervised runner path pins DNS results and applies scoped egress.
_PINNED_TARGET_SCANNERS = frozenset({
    "nmap", "nikto", "gobuster", "wapiti", "wapiti_getcookie", "ffuf", "nuclei", "wpscan", "sqlmap",
    "commix", "whatweb", "arjun", "netexec", "hydra",
})
# Stable operation identities (not scanner or executable names). These are
# conservative aliases for the currently admitted, fixed-argv local adapters.
# An alias has no permission/validation authority of its own.
SEMANTIC_OPERATION_IDS = {
    tool_id: capability_id
    for capability_id, tool_id in SEMANTIC_OPERATION_TO_TOOL.items()
}
if set(SEMANTIC_OPERATION_IDS) != set(_CATALOG_TARGETS):
    raise RuntimeError("semantic operation map and admitted adapter list differ")

_ADAPTER_SERIES = "catalog-v2"
# Child scanners receive only the small set of process settings needed to
# locate binaries and preserve readable output. Credentials, proxy routes,
# Python import hooks, and user-specific configuration paths must never be
# inherited from the WHAXON server process.
_PROVIDER_ENVIRONMENT_KEYS = frozenset({
    "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "NO_COLOR",
    "SYSTEMROOT", "WINDIR", "PATHEXT",
})


def _provider_process_environment(*, isolated_home: str | None = None) -> dict[str, str]:
    """Build a minimal environment for a catalog scanner subprocess.

    This prevents ambient proxy routing and secret/configuration leakage. A
    caller may provide a fresh private HOME for tools that require one; the
    caller owns its creation and cleanup. This does not sandbox network
    syscalls: deployment still needs an OS/container egress policy.
    """
    environment = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in _PROVIDER_ENVIRONMENT_KEYS
    }
    if isolated_home is not None:
        if not isinstance(isolated_home, str) or not isolated_home:
            raise ValueError("isolated provider home must be a non-empty path")
        environment["HOME"] = isolated_home
    return environment


_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def _valid_host(host: str) -> bool:
    if not isinstance(host, str) or not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if len(host) > 253 or not host.isascii():
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in host.rstrip(".").split("."))


def _target_type(target: str) -> str:
    """Classify a literal network target without DNS lookups or side effects."""
    if not isinstance(target, str) or not target or target != target.strip():
        raise ValueError("target must be a non-empty normalized string")
    if any(ord(char) < 33 or ord(char) == 127 for char in target):
        raise ValueError("target contains control characters or whitespace")
    if "://" in target:
        try:
            parsed = urlsplit(target)
            hostname, port = parsed.hostname, parsed.port
        except ValueError as exc:
            raise ValueError("invalid URL authority") from exc
        if (
            parsed.scheme not in ("http", "https") or not hostname
            or not _valid_host(hostname) or not parsed.netloc
            or parsed.username is not None or parsed.password is not None
            or parsed.fragment or (port is not None and port <= 0)
        ):
            raise ValueError("unsupported URL target")
        return "url"
    try:
        ipaddress.ip_address(target.strip("[]"))
        return "ip"
    except ValueError:
        if not _valid_host(target) or ":" in target or any(
            char in target for char in "/?#@\\[]"
        ):
            raise ValueError("invalid hostname target") from None
        return "hostname"


def _catalog_version(tool) -> str:
    """Version the tool identity and argv contract, not its availability."""
    scope_mode = "pinned_network" if getattr(tool, "id", "") in _PINNED_TARGET_SCANNERS else "network"
    fields = {
        key: getattr(tool, key, "") for key in (
            "id", "binary", "args", "transport", "outfile_flag", "command",
        )
    }
    fields["scope_mode"] = scope_mode
    digest = hashlib.sha256(
        json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return f"{_ADAPTER_SERIES}.{digest}"


def _hydra_wordlist_info(tool) -> dict[str, Any]:
    """Return stable evidence for the configured local Hydra wordlist."""
    import hashlib
    import os
    import shlex
    import stat

    try:
        tokens = shlex.split((getattr(tool, "args", "") or "").format(target="target"))
        index = tokens.index("-P")
        path = tokens[index + 1]
        descriptor = os.open(
            path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        )
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                return {}
            digest = hashlib.sha256()
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        finally:
            os.close(descriptor)
        return {
            "path": path,
            "sha256": digest.hexdigest(),
            "size_bytes": metadata.st_size,
            "mtime_ns": metadata.st_mtime_ns,
        }
    except (ValueError, IndexError, OSError, TypeError):
        return {}


def _tool_available(tool) -> bool:
    """Check live binary and required local data; qualification remains separate."""
    if tool is None or not bool(getattr(tool, "available", False)):
        return False
    binary = getattr(tool, "binary", "")
    return not (binary and shutil.which(binary) is None)


_HYDRA_SERVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_HYDRA_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@][A-Za-z0-9._@-]{0,127}$")
_HYDRA_SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_HYDRA_CREDENTIAL_SOURCE_ENV = "WHAXON_HYDRA_CREDENTIAL_SOURCES_JSON"
_HYDRA_CREDENTIAL_SOURCE_LIMIT = 64 * 1024 * 1024
_HYDRA_CREDENTIAL_SOURCE_KINDS = frozenset({
    "username_file", "password_file", "combo_file", "ssh_private_key", "url_file",
})


def _hydra_credential_sources_inventory() -> list[dict[str, Any]]:
    """List operator-configured source IDs without exposing paths or digests."""
    raw = os.environ.get(_HYDRA_CREDENTIAL_SOURCE_ENV, "")
    try:
        registry = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return []
    if (
        not isinstance(registry, dict)
        or len(registry) > 1000
        or any(
            not isinstance(key, str)
            or not _HYDRA_SOURCE_ID_RE.fullmatch(key)
            for key in registry
        )
    ):
        return []
    rows = []
    for source_id in sorted(registry):
        entry = registry[source_id]
        row = {
            "source_id": source_id,
            "kind": entry.get("kind") if isinstance(entry, dict) else None,
            "available": False,
        }
        try:
            evidence = _hydra_credential_source(source_id)
            row.update({"kind": evidence["kind"], "available": True,
                        "size_bytes": evidence["size_bytes"]})
        except (ValueError, OSError):
            pass
        rows.append(row)
    return rows

def _hydra_credential_source(source_id: str) -> dict[str, Any]:
    """Resolve an opaque source ID from operator configuration and fingerprint its file.

    Plan inputs never contain credential paths or content digests. The process
    configuration maps source IDs to protected local files; the immutable plan
    receives only the server-computed kind, byte size, and SHA-256 fingerprint.
    """
    import stat

    if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
        raise ValueError("Hydra credential source ID is invalid")
    raw_registry = os.environ.get(_HYDRA_CREDENTIAL_SOURCE_ENV, "")
    if not raw_registry:
        raise ValueError("Hydra credential source registry is not configured")
    try:
        registry = json.loads(raw_registry)
    except (TypeError, ValueError) as exc:
        raise ValueError("Hydra credential source registry is invalid") from exc
    if not isinstance(registry, dict) or any(
        not isinstance(key, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(key)
        for key in registry
    ):
        raise ValueError("Hydra credential source registry is invalid")
    entry = registry.get(source_id)
    if not isinstance(entry, dict) or set(entry) != {"kind", "path"}:
        raise ValueError("Hydra credential source ID is not configured")
    kind, path = entry.get("kind"), entry.get("path")
    if not isinstance(kind, str) or kind not in _HYDRA_CREDENTIAL_SOURCE_KINDS:
        raise ValueError("Hydra credential source type is unsupported")
    if not isinstance(path, str) or not os.path.isabs(path) or path != os.path.normpath(path):
        raise ValueError("Hydra credential source configuration is invalid")
    descriptor = os.open(
        path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_size <= 0
            or metadata.st_size > _HYDRA_CREDENTIAL_SOURCE_LIMIT
            or metadata.st_uid not in (os.getuid(), 0)
            or metadata.st_mode & 0o077
        ):
            raise ValueError("Hydra credential source file is unsafe or exceeds 64 MiB")
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    finally:
        os.close(descriptor)
    return {
        "source_id": source_id,
        "kind": kind,
        "sha256": digest.hexdigest(),
        "size_bytes": metadata.st_size,
    }


def _hydra_source_id(inputs: dict[str, Any], field: str) -> str:
    value = inputs.get(field)
    if not isinstance(value, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(value):
        raise ValueError(f"Hydra credential source ID is invalid: {field}")
    return value


def _hydra_source_specs(inputs: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    mode = inputs.get("credential_mode", "catalog_wordlist")
    if mode in {"catalog_wordlist", "generated_mask"}:
        return ()
    if mode == "single_user_password_list":
        return (("password_source_id", _hydra_source_id(inputs, "password_source_id")),)
    if mode == "user_list_password_list":
        return (
            ("username_source_id", _hydra_source_id(inputs, "username_source_id")),
            ("password_source_id", _hydra_source_id(inputs, "password_source_id")),
        )
    if mode == "combo_file":
        return (("combo_source_id", _hydra_source_id(inputs, "combo_source_id")),)
    if mode == "ssh_private_key":
        return (("ssh_key_source_id", _hydra_source_id(inputs, "ssh_key_source_id")),)
    if mode == "proxy_url_list":
        return (("url_source_id", _hydra_source_id(inputs, "url_source_id")),)
    if mode == "oracle_sid_list":
        return (("sid_source_id", _hydra_source_id(inputs, "sid_source_id")),)
    raise ValueError("Hydra credential mode is unsupported")


def pin_hydra_credential_sources(capability_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Return proposal inputs with server-owned credential source evidence pinned."""
    if capability_id not in {"tool.hydra", "credentials.authentication.audit"}:
        return inputs
    pinned = []
    for field, source_id in _hydra_source_specs(inputs):
        evidence = _hydra_credential_source(source_id)
        expected_kind = {"username_source_id": "username_file",
                         "password_source_id": "password_file",
                         "combo_source_id": "combo_file",
                         "ssh_key_source_id": "ssh_private_key",
                         "url_source_id": "url_file",
                         "sid_source_id": "username_file"}[field]
        if evidence["kind"] != expected_kind:
            raise ValueError(f"configured Hydra source {field} has the wrong source type")
        pinned.append(evidence)
    return {**inputs, "credential_source_fingerprint": pinned}


def _validate_hydra_credential_pins(inputs: dict[str, Any]) -> None:
    specs = _hydra_source_specs(inputs)
    expected = inputs.get("credential_source_fingerprint")
    if not specs:
        if expected not in (None, []):
            raise ValueError("unexpected Hydra credential source fingerprint")
        return
    if not isinstance(expected, list) or len(expected) != len(specs):
        raise ValueError("Hydra credential sources were not pinned at proposal time")
    current = []
    for field, source_id in specs:
        evidence = _hydra_credential_source(source_id)
        expected_kind = {"username_source_id": "username_file",
                         "password_source_id": "password_file",
                         "combo_source_id": "combo_file",
                         "ssh_key_source_id": "ssh_private_key",
                         "url_source_id": "url_file",
                         "sid_source_id": "username_file"}[field]
        if evidence["kind"] != expected_kind:
            raise ValueError(f"configured Hydra source {field} has the wrong source type")
        current.append(evidence)
    if current != expected:
        raise ValueError("Hydra credential source changed after plan approval")

_HYDRA_MODULES = (
    "adam6500", "afp", "asterisk", "cisco", "cisco-enable", "cobaltstrike", "cvs", "firebird",
    "ftp", "ftps", "http-head", "http-get", "http-post", "https-head",
    "https-get", "https-post", "http-get-form", "http-post-form",
    "https-get-form", "https-post-form", "http-proxy", "http-proxy-urlenum",
    "icq", "imap", "imaps", "irc", "ldap2", "ldap2s", "ldap3",
    "ldap3-crammd5", "ldap3-crammd5s", "ldap3-digestmd5", "ldap3-digestmd5s", "ldap3s", "mssql", "mysql",
    "mysql5", "ncp", "nntp", "oracle", "oracle-listener", "oracle-sid",
    "pcanywhere", "pcnfs", "pop3", "pop3s", "postgres", "rdp", "radmin2",
    "redis", "rexec", "rlogin", "rpcap", "rsh", "rtsp", "s7-300", "sapr3",
    "sip", "smb", "smb2", "smtp", "smtps", "smtp-enum", "snmp", "socks5",
    "ssh", "sshkey", "svn", "teamspeak", "telnet", "telnets", "vmauthd",
    "vnc", "xmpp", "mongodb", "memcached",
)
_HYDRA_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "credential_mode": {
    "type": "string",
    "enum": ["catalog_wordlist", "single_user_password_list", "user_list_password_list", "combo_file", "generated_mask", "ssh_private_key", "proxy_url_list", "oracle_sid_list"],
    "x-whaxon-mode-fields": {
        "catalog_wordlist": ["username"],
        "single_user_password_list": ["username", "password_source_id"],
        "user_list_password_list": ["username_source_id", "password_source_id"],
        "combo_file": ["combo_source_id"],
        "generated_mask": ["username", "mask_min_length", "mask_max_length", "mask_charset"],
        "ssh_private_key": ["username", "ssh_key_source_id"],
        "proxy_url_list": ["url_source_id"],
        "oracle_sid_list": ["sid_source_id"],
    },
},
        "username": {"type": "string", "pattern": _HYDRA_USERNAME_RE.pattern, "x-whaxon-modes": ["catalog_wordlist", "single_user_password_list", "generated_mask", "ssh_private_key"], "x-whaxon-required-when": {"credential_mode": ["catalog_wordlist", "single_user_password_list", "generated_mask", "ssh_private_key"]}},
        "username_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["user_list_password_list"], "x-whaxon-required-when": {"credential_mode": "user_list_password_list"}},
        "sid_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["oracle_sid_list"], "x-whaxon-required-when": {"credential_mode": "oracle_sid_list"}},
        "password_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["single_user_password_list", "user_list_password_list"], "x-whaxon-required-when": {"credential_mode": ["single_user_password_list", "user_list_password_list"]}},
        "combo_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["combo_file"], "x-whaxon-required-when": {"credential_mode": "combo_file"}},
        "credential_source_fingerprint": {
            "type": "array", "items": {"type": "object"},
            "x-whaxon-auto-pin": True,
        },
        "service": {"type": "string", "enum": list(dict.fromkeys(_HYDRA_MODULES))},
        "module_options": {
    "type": "object",
    "properties": {
        "http_proxy_destination_url": {"type": "string", "maxLength": 2048, "x-whaxon-services": ["http-proxy"], "x-whaxon-required-when": {"service": "http-proxy"}},
        "http_path": {"type": "string", "maxLength": 512, "x-whaxon-services": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"], "x-whaxon-required-when": {"service": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"]}},
        "http_form_fields": {"type": "string", "maxLength": 1024, "x-whaxon-services": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"], "x-whaxon-required-when": {"service": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"]}},
        "http_failure_marker": {"type": "string", "maxLength": 128, "x-whaxon-services": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"]},
        "http_success_marker": {"type": "string", "maxLength": 128, "x-whaxon-services": ["http-get-form", "http-post-form", "https-get-form", "https-post-form"]},
        "smb_method": {"type": "string", "enum": ["Local", "Domain", "Hash", "Machine", "NTLMV2", "NTLM", "LMV2", "LM"], "x-whaxon-services": ["smb"], "x-whaxon-required-when": {"service": "smb"}},
        "smb2_workgroup": {"type": "string", "maxLength": 64, "x-whaxon-services": ["smb2"]},
        "smb2_netbios": {"type": "string", "maxLength": 64, "x-whaxon-services": ["smb2"]},
        "smb2_nthash": {"type": "boolean", "x-whaxon-services": ["smb2"]},
        "database": {"type": "string", "maxLength": 64, "x-whaxon-services": ["mysql", "mysql5", "postgres", "mongodb"]},
        "oracle_sid": {"type": "string", "maxLength": 64, "x-whaxon-services": ["oracle"]},
        "oracle_listener_mode": {"type": "string", "enum": ["PLAIN", "CLEAR"], "x-whaxon-services": ["oracle-listener"]},
        "auth_type": {"type": "string", "enum": ["USER", "LOGIN", "PLAIN", "CLEAR", "APOP", "CRAM-MD5", "CRAM-SHA1", "CRAM-SHA256", "DIGEST-MD5", "NTLM", "SCRAM-SHA1"], "x-whaxon-services": ["smtp", "smtps", "imap", "imaps", "pop3", "pop3s", "nntp", "xmpp"]},
        "starttls": {"type": "boolean", "x-whaxon-services": ["smtp", "imap", "pop3"]},
        "ldap_dn_template": {"type": "string", "maxLength": 512, "x-whaxon-services": ["ldap2", "ldap2s", "ldap3", "ldap3s", "ldap3-crammd5", "ldap3-crammd5s", "ldap3-digestmd5", "ldap3-digestmd5s"]},
        "cisco_initial_enter": {"type": "boolean", "x-whaxon-services": ["cisco"]},
        "ncp_context": {"type": "string", "maxLength": 128, "x-whaxon-services": ["ncp"]},
        "rtsp_path": {"type": "string", "maxLength": 256, "x-whaxon-services": ["rtsp"]},
        "rdp_domain": {"type": "string", "maxLength": 253, "x-whaxon-services": ["rdp"]},
        "cvs_repository": {"type": "string", "maxLength": 256, "x-whaxon-services": ["cvs"]},
        "svn_repository": {"type": "string", "maxLength": 256, "x-whaxon-services": ["svn"]},
        "firebird_database_path": {"type": "string", "maxLength": 256, "x-whaxon-services": ["firebird"]},
        "smtp_enum_command": {"type": "string", "enum": ["VRFY", "EXPN", "RCPT"], "x-whaxon-services": ["smtp-enum"]},
        "snmp_version": {"type": "integer", "enum": [1, 2, 3], "x-whaxon-services": ["snmp"]},
        "snmp_auth": {"type": "string", "enum": ["MD5", "SHA"], "x-whaxon-services": ["snmp"]},
        "snmp_privacy": {"type": "string", "enum": ["DES", "AES"], "x-whaxon-services": ["snmp"]},
        "smb_scope": {"type": "string", "enum": ["Local", "Domain"], "x-whaxon-services": ["smb"]},
        "smb_secret_type": {"type": "string", "enum": ["Plain", "Hash", "Machine"], "x-whaxon-services": ["smb"]},
        "smb_dialect": {"type": "string", "enum": ["NTLMV2", "NTLM", "LMV2", "LM"], "x-whaxon-services": ["smb"]},
        "smb_trusted_domain": {"type": "string", "maxLength": 253, "x-whaxon-services": ["smb"]},
    },
    "additionalProperties": False,
},
        "port": {"type": "integer", "minimum": 1, "maximum": 65535},
        "max_runtime_s": {"type": "integer", "minimum": 1, "maximum": 300},
        "max_attempts": {"type": "integer", "minimum": 1, "maximum": 10000},
        "mask_min_length": {"type": "integer", "minimum": 1, "maximum": 8, "x-whaxon-modes": ["generated_mask"], "x-whaxon-required-when": {"credential_mode": "generated_mask"}},
        "mask_max_length": {"type": "integer", "minimum": 1, "maximum": 8, "x-whaxon-modes": ["generated_mask"], "x-whaxon-required-when": {"credential_mode": "generated_mask"}},
        "mask_charset": {"type": "string", "pattern": "^[aA1!]{1,4}$", "x-whaxon-modes": ["generated_mask"], "x-whaxon-required-when": {"credential_mode": "generated_mask"}},
        "ssh_key_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["ssh_private_key"], "x-whaxon-required-when": {"credential_mode": "ssh_private_key"}},
        "url_source_id": {"type": "string", "pattern": _HYDRA_SOURCE_ID_RE.pattern, "x-whaxon-modes": ["proxy_url_list"], "x-whaxon-required-when": {"credential_mode": "proxy_url_list"}},
        "secondary_targets": {"type": "array", "maxItems": 256, "items": {"type": "string", "maxLength": 2048}, "x-whaxon-services": ["http-proxy", "http-proxy-urlenum"], "x-whaxon-required-when": {"service": ["http-proxy", "http-proxy-urlenum"]}},
        "attempt_interval_s": {"type": "integer", "minimum": 1, "maximum": 60},
        "response_timeout_s": {"type": "integer", "minimum": 1, "maximum": 60},
        "ip_family": {"type": "string", "enum": ["auto", "ipv4", "ipv6"]},
        "force_tls": {"type": "boolean"},
        "user_order": {"type": "boolean"},
        "stop_after_first_success": {"type": "boolean"},
        "extra_tries": {"type": "string", "enum": ["none", "n", "s", "r", "nsr"]},
    },
    "required": ["credential_mode", "service", "port", "max_runtime_s",
                 "max_attempts", "attempt_interval_s"],
    "additionalProperties": False,
}


def _hydra_normalize_target_url(value: Any) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 2048:
        raise ValueError("Hydra proxy destination URL is invalid")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Hydra proxy destination URL is invalid") from exc
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc or not host
            or not _valid_host(host) or parsed.username is not None or parsed.password is not None
            or parsed.fragment or any(ord(char) < 33 or ord(char) == 127 for char in value)):
        raise ValueError("Hydra proxy destination must be an absolute HTTP(S) URL without credentials or fragment")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Hydra proxy destination port is invalid")
    authority_host = f"[{host.lower()}]" if ":" in host else host.lower()
    authority_port = port if port is not None else (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    return f"{parsed.scheme.lower()}://{authority_host}:{authority_port}{path}" + (f"?{parsed.query}" if parsed.query else "")


def _validate_hydra_module_options(service: str, options: dict[str, Any]) -> dict[str, Any]:
    forms = {"http-get-form", "http-post-form", "https-get-form", "https-post-form"}
    if service in forms:
        allowed = {"http_path", "http_form_fields", "http_failure_marker", "http_success_marker"}
        if not {"http_path", "http_form_fields"} <= set(options):
            raise ValueError("Hydra HTTP form modules require path and form fields")
        if ("http_failure_marker" in options) == ("http_success_marker" in options):
            raise ValueError("provide exactly one Hydra HTTP failure or success marker")
        path, fields = options["http_path"], options["http_form_fields"]
        marker = options.get("http_failure_marker", options.get("http_success_marker"))
        if (not isinstance(path, str) or not path.startswith("/") or ":" in path
                or any(ord(char) < 33 or ord(char) == 127 for char in path)
                or not isinstance(fields, str) or ":" in fields
                or "^USER^" not in fields or "^PASS^" not in fields
                or any(ord(char) < 32 or ord(char) == 127 for char in fields)
                or not isinstance(marker, str) or not marker or ":" in marker
                or any(ord(char) < 32 or ord(char) == 127 for char in marker)):
            raise ValueError("Hydra HTTP form syntax is invalid or missing placeholders")
    elif service == "http-proxy":
        allowed = {"http_proxy_destination_url"}
        if "http_proxy_destination_url" not in options:
            raise ValueError("Hydra http-proxy requires an explicit destination URL")
        _hydra_normalize_target_url(options["http_proxy_destination_url"])
    elif service == "http-proxy-urlenum":
        allowed = set()
    elif service == "smb":
        allowed = {"smb_method", "smb_scope", "smb_secret_type", "smb_dialect", "smb_trusted_domain"}
        if not options:
            raise ValueError("Hydra SMB requires a typed authentication method")
        if options.get("smb_method") is not None and set(options) != {"smb_method"}:
            raise ValueError("smb_method cannot be combined with structured SMB method fields")
        if "smb_method" in options and options["smb_method"] not in {"Local", "Domain", "Hash", "Machine", "NTLMV2", "NTLM", "LMV2", "LM"}:
            raise ValueError("Hydra SMB authentication method is unsupported")
        if "smb_trusted_domain" in options and (not isinstance(options["smb_trusted_domain"], str) or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", options["smb_trusted_domain"])):
            raise ValueError("Hydra SMB trusted domain is invalid")
    elif service == "smb2":
        allowed = {"smb2_workgroup", "smb2_netbios", "smb2_nthash"}
        for field in ("smb2_workgroup", "smb2_netbios"):
            value = options.get(field)
            if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", value)):
                raise ValueError("Hydra SMB2 identity option is invalid")
        if "smb2_nthash" in options and type(options["smb2_nthash"]) is not bool:
            raise ValueError("Hydra SMB2 nthash option must be boolean")
    else:
        allowed = set()
        string_fields = {
            "database", "oracle_sid", "ldap_dn_template", "ncp_context",
            "rtsp_path", "rdp_domain", "cvs_repository", "svn_repository",
            "firebird_database_path",
        }
        if service in {"mysql", "mysql5", "postgres", "mongodb"}:
            allowed.add("database")
        if service == "oracle":
            allowed.add("oracle_sid")
        if service in {"smtp", "smtps", "imap", "imaps", "pop3", "pop3s", "nntp", "xmpp"}:
            allowed.add("auth_type")
        if service in {"smtp", "imap", "pop3"}:
            allowed.add("starttls")
        if service in {"ldap2", "ldap2s", "ldap3", "ldap3s", "ldap3-crammd5", "ldap3-crammd5s", "ldap3-digestmd5", "ldap3-digestmd5s"}:
            allowed.add("ldap_dn_template")
        if service == "cisco":
            allowed.add("cisco_initial_enter")
        if service == "ncp":
            allowed.add("ncp_context")
        if service == "rtsp":
            allowed.add("rtsp_path")
        if service == "rdp":
            allowed.add("rdp_domain")
        if service == "cvs":
            allowed.add("cvs_repository")
        if service == "svn":
            allowed.add("svn_repository")
        if service == "firebird":
            allowed.add("firebird_database_path")
        if service == "smtp-enum":
            allowed.add("smtp_enum_command")
        if service == "oracle-listener":
            allowed.add("oracle_listener_mode")
        if service == "snmp":
            allowed.update({"snmp_version", "snmp_auth", "snmp_privacy"})
        for field in string_fields & allowed:
            value = options.get(field)
            if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._$:/,=+^ -]{1,512}", value)):
                raise ValueError(f"Hydra {field} contains unsupported characters")
        if "ldap_dn_template" in options and "^USER^" not in options["ldap_dn_template"]:
            raise ValueError("Hydra LDAP DN template must contain ^USER^")
        if "rdp_domain" in options and not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", options["rdp_domain"]):
            raise ValueError("Hydra RDP domain is invalid")
        for field in ("starttls", "cisco_initial_enter"):
            if field in options and type(options[field]) is not bool:
                raise ValueError(f"Hydra {field} option must be boolean")
        if "auth_type" in options:
            choices = {
                "smtp": {"LOGIN", "PLAIN", "CRAM-MD5", "DIGEST-MD5", "NTLM"},
                "smtps": {"LOGIN", "PLAIN", "CRAM-MD5", "DIGEST-MD5", "NTLM"},
                "imap": {"CLEAR", "APOP", "LOGIN", "PLAIN", "CRAM-MD5", "CRAM-SHA1", "CRAM-SHA256", "DIGEST-MD5", "NTLM"},
                "imaps": {"CLEAR", "APOP", "LOGIN", "PLAIN", "CRAM-MD5", "CRAM-SHA1", "CRAM-SHA256", "DIGEST-MD5", "NTLM"},
                "pop3": {"CLEAR", "LOGIN", "PLAIN", "CRAM-MD5", "CRAM-SHA1", "CRAM-SHA256", "DIGEST-MD5", "NTLM"},
                "pop3s": {"CLEAR", "LOGIN", "PLAIN", "CRAM-MD5", "CRAM-SHA1", "CRAM-SHA256", "DIGEST-MD5", "NTLM"},
                "nntp": {"USER", "LOGIN", "PLAIN", "CRAM-MD5", "DIGEST-MD5", "NTLM"},
                "xmpp": {"LOGIN", "PLAIN", "CRAM-MD5", "DIGEST-MD5", "SCRAM-SHA1"},
            }.get(service, set())
            if options["auth_type"] not in choices:
                raise ValueError("Hydra authentication type is unsupported for the selected service")
        if "smtp_enum_command" in options and options["smtp_enum_command"] not in {"VRFY", "EXPN", "RCPT"}:
            raise ValueError("Hydra SMTP enumeration command is unsupported")
        if "oracle_listener_mode" in options and options["oracle_listener_mode"] not in {"PLAIN", "CLEAR"}:
            raise ValueError("Hydra Oracle listener mode is unsupported")
        if "snmp_version" in options and options["snmp_version"] not in {1, 2, 3}:
            raise ValueError("Hydra SNMP version is unsupported")
        if "snmp_auth" in options and options["snmp_auth"] not in {"MD5", "SHA"}:
            raise ValueError("Hydra SNMP auth algorithm is unsupported")
        if "snmp_privacy" in options and options["snmp_privacy"] not in {"DES", "AES"}:
            raise ValueError("Hydra SNMP privacy algorithm is unsupported")
        if service == "snmp" and (("snmp_auth" in options or "snmp_privacy" in options) and options.get("snmp_version", 1) != 3):
            raise ValueError("SNMP auth/privacy options require SNMPv3")
    if set(options) - allowed:
        raise ValueError("Hydra module options do not match selected service")
    return options



def _validate_hydra_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(inputs, dict):
        raise ValueError("Hydra inputs must be an object")
    required = set(_HYDRA_INPUT_SCHEMA["required"])
    if required - set(inputs):
        raise ValueError("Hydra is missing required plan inputs")
    allowed = set(_HYDRA_INPUT_SCHEMA["properties"])
    if set(inputs) - allowed:
        raise ValueError("unexpected Hydra input")
    mode = inputs.get("credential_mode", "catalog_wordlist")
    username = inputs.get("username")
    service = inputs.get("service")
    if not isinstance(service, str) or not service:
        raise ValueError("Hydra service module is invalid")
    port, runtime = inputs.get("port"), inputs.get("max_runtime_s")
    attempts, interval = inputs.get("max_attempts", 100), inputs.get("attempt_interval_s")
    response_timeout = inputs.get("response_timeout_s", 5)
    ip_family = inputs.get("ip_family", "auto")
    extra_tries = inputs.get("extra_tries", "none")
    force_tls = inputs.get("force_tls", False)
    user_order = inputs.get("user_order", False)
    stop_after_first_success = inputs.get(
        "stop_after_first_success",
        service not in {"oracle-sid", "http-proxy-urlenum"},
    )
    if any(type(value) is not bool for value in (force_tls, user_order, stop_after_first_success)):
        raise ValueError("Hydra boolean options must be booleans")
    if user_order and mode != "user_list_password_list":
        raise ValueError("Hydra user_order is supported only with a username list")
    if mode not in {"catalog_wordlist", "single_user_password_list",
                    "user_list_password_list", "combo_file", "generated_mask", "ssh_private_key", "proxy_url_list", "oracle_sid_list"}:
        raise ValueError("Hydra credential mode is unsupported")
    mode_fields = {
        "catalog_wordlist": {"username"},
        "single_user_password_list": {"username", "password_source_id"},
        "user_list_password_list": {"username_source_id", "password_source_id"},
        "combo_file": {"combo_source_id"},
        "ssh_private_key": {"username", "ssh_key_source_id"},
        "generated_mask": {"username", "mask_min_length", "mask_max_length", "mask_charset"},
        "proxy_url_list": {"url_source_id"},
        "oracle_sid_list": {"sid_source_id"},
    }
    credential_fields = {
        "username", "username_source_id", "password_source_id", "combo_source_id",
        "mask_min_length", "mask_max_length", "mask_charset", "ssh_key_source_id", "url_source_id",
        "sid_source_id",
    }
    if (set(inputs) & credential_fields) - mode_fields[mode]:
        raise ValueError("Hydra credential inputs do not match credential_mode")
    if mode in {"catalog_wordlist", "single_user_password_list", "generated_mask", "ssh_private_key"}:
        if not isinstance(username, str) or not _HYDRA_USERNAME_RE.fullmatch(username):
            raise ValueError("Hydra username is invalid")
    elif mode == "user_list_password_list":
        source_id = inputs.get("username_source_id")
        if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
            raise ValueError("Hydra username source ID is invalid")
    elif mode == "combo_file":
        source_id = inputs.get("combo_source_id")
        if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
            raise ValueError("Hydra combo source ID is invalid")
    elif mode == "proxy_url_list":
        source_id = inputs.get("url_source_id")
        if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
            raise ValueError("Hydra URL source ID is invalid")
    elif mode == "oracle_sid_list":
        source_id = inputs.get("sid_source_id")
        if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
            raise ValueError("Hydra Oracle SID source ID is invalid")
    if mode in {"single_user_password_list", "user_list_password_list"}:
        source_id = inputs.get("password_source_id")
        if not isinstance(source_id, str) or not _HYDRA_SOURCE_ID_RE.fullmatch(source_id):
            raise ValueError("Hydra password source ID is invalid")
    if mode == "generated_mask":
        mask_min = inputs.get("mask_min_length")
        mask_max = inputs.get("mask_max_length")
        charset = inputs.get("mask_charset")
        if (type(mask_min) is not int or type(mask_max) is not int
                or not 1 <= mask_min <= mask_max <= 8
                or not isinstance(charset, str)
                or not re.fullmatch(r"[aA1!]{1,4}", charset)
                or len(set(charset)) != len(charset)):
            raise ValueError("Hydra generated mask requires bounded lengths and supported charset aliases")
    if (service == "sshkey") != (mode == "ssh_private_key"):
        raise ValueError("Hydra sshkey requires the typed ssh_private_key mode")
    if (service == "http-proxy-urlenum") != (mode == "proxy_url_list"):
        raise ValueError("Hydra http-proxy-urlenum requires the typed proxy_url_list mode")
    if (service == "oracle-sid") != (mode == "oracle_sid_list"):
        raise ValueError("Hydra oracle-sid requires the typed oracle_sid_list mode")
    if mode in {"ssh_private_key", "oracle_sid_list"} and extra_tries != "none":
        raise ValueError("Hydra SSH key and Oracle SID checks do not support password extra-try modes")
    
    if service not in _HYDRA_INPUT_SCHEMA["properties"]["service"]["enum"]:
        raise ValueError("Hydra service module is unsupported")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Hydra requires one authorized TCP port")
    if type(runtime) is not int or not 1 <= runtime <= 300:
        raise ValueError("Hydra max_runtime_s must be from 1 to 300")
    if type(attempts) is not int or not 1 <= attempts <= 10000:
        raise ValueError("Hydra max_attempts must be from 1 to 10000")
    if type(interval) is not int or not 1 <= interval <= 60:
        raise ValueError("Hydra attempt_interval_s must be from 1 to 60")
    if type(response_timeout) is not int or not 1 <= response_timeout <= 60:
        raise ValueError("Hydra response_timeout_s must be from 1 to 60")
    if ip_family not in {"auto", "ipv4", "ipv6"}:
        raise ValueError("Hydra IP family is unsupported")
    if extra_tries not in {"none", "n", "s", "r", "nsr"}:
        raise ValueError("Hydra extra-try mode is unsupported")
    options = inputs.get("module_options", {})
    if not isinstance(options, dict):
        raise ValueError("Hydra module_options must be an object")
    options = _validate_hydra_module_options(service, options)
    secondary = inputs.get("secondary_targets", [])
    if not isinstance(secondary, list) or len(secondary) > 256:
        raise ValueError("Hydra secondary_targets must be a bounded URL list")
    normalized_secondary = [_hydra_normalize_target_url(item) for item in secondary]
    if len(set(normalized_secondary)) != len(normalized_secondary):
        raise ValueError("Hydra secondary_targets contains duplicates")
    if service == "http-proxy":
        expected = [_hydra_normalize_target_url(options["http_proxy_destination_url"])]
        if normalized_secondary != expected:
            raise ValueError("Hydra proxy destination must exactly match the plan-bound secondary target")
    elif service == "http-proxy-urlenum":
        specs = _hydra_source_specs(inputs)
        fingerprint = inputs.get("credential_source_fingerprint", [])
        rows = _hydra_source_text(specs[0][1], fingerprint[0]) if specs and fingerprint else []
        pinned_urls = [_hydra_normalize_target_url(item) for item in rows]
        if not pinned_urls or pinned_urls != normalized_secondary:
            raise ValueError("Hydra URL list must exactly match pinned, plan-bound secondary targets")
        if len(pinned_urls) > attempts:
            raise ValueError("Hydra URL enumeration exceeds max_attempts")
    elif normalized_secondary:
        raise ValueError("secondary_targets are only valid for typed Hydra proxy services")
    _validate_hydra_credential_pins(inputs)
    return {
        **inputs,
        "credential_mode": mode, "username": username, "service": service,
        "port": port, "max_runtime_s": runtime, "max_attempts": attempts,
        "attempt_interval_s": interval, "response_timeout_s": response_timeout,
        "ip_family": ip_family, "extra_tries": extra_tries,
        "force_tls": force_tls, "user_order": user_order,
        "stop_after_first_success": stop_after_first_success,
        "module_options": options,
        "secondary_targets": normalized_secondary,
    }


def _hydra_source_text(source_id: str, expected: dict[str, Any]) -> list[str]:
    """Read a pinned source once, checking metadata and content on that descriptor."""
    import stat
    entry = _hydra_source_registry_entry(source_id)
    descriptor = os.open(entry["path"], os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        metadata = os.fstat(descriptor)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_size <= 0
                or metadata.st_size > _HYDRA_CREDENTIAL_SOURCE_LIMIT
                or metadata.st_uid not in (os.getuid(), 0)
                or metadata.st_mode & 0o077):
            raise ValueError("Hydra credential source is not a private bounded regular file")
        digest = hashlib.sha256()
        chunks = []
        total = 0
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > _HYDRA_CREDENTIAL_SOURCE_LIMIT:
                    raise ValueError("Hydra credential source exceeds 64 MiB")
                digest.update(chunk)
                chunks.append(chunk)
        actual = {"source_id": source_id, "kind": entry["kind"],
                  "sha256": digest.hexdigest(), "size_bytes": total}
        if actual != expected:
            raise ValueError("Hydra credential source changed after plan approval")
        raw = b"".join(chunks)
    finally:
        os.close(descriptor)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Hydra credential source must be UTF-8 text") from exc
    if "\x00" in text or any(ord(char) < 32 and char not in "\r\n\t" for char in text):
        raise ValueError("Hydra credential source contains control characters")
    rows = text.splitlines()
    if not rows or any(not row for row in rows):
        raise ValueError("Hydra credential source contains an empty entry")
    return rows


def _hydra_source_registry_entry(source_id: str) -> dict[str, str]:
    raw_registry = os.environ.get(_HYDRA_CREDENTIAL_SOURCE_ENV, "")
    try:
        registry = json.loads(raw_registry)
    except (TypeError, ValueError) as exc:
        raise ValueError("Hydra credential source registry is invalid") from exc
    entry = registry.get(source_id) if isinstance(registry, dict) else None
    if not isinstance(entry, dict) or set(entry) != {"kind", "path"}:
        raise ValueError("Hydra credential source ID is not configured")
    return entry


def _hydra_write_staged_file(directory: Path, name: str, rows: list[str]) -> Path:
    if not rows:
        raise ValueError("Hydra staged credential file is empty")
    path = directory / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o400)
    try:
        os.fchmod(descriptor, 0o400)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n", closefd=False) as stream:
            for row in rows:
                stream.write(row)
                stream.write("\n")
    finally:
        os.close(descriptor)
    return path


def _hydra_mask_characters(spec: str) -> str:
    pools = {
        "a": "abcdefghijklmnopqrstuvwxyz", "A": "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "1": "0123456789", "!": " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
    }
    if not isinstance(spec, str) or not spec or any(char not in pools for char in spec):
        raise ValueError("Hydra mask charset must use supported aliases a, A, 1, !")
    chars = "".join(dict.fromkeys("".join(pools[char] for char in spec)))
    return chars


def _hydra_service_uses_tls(service: str, force_tls: bool = False) -> bool:
    """Match Hydra's secure service aliases to its SSL transport switch."""
    return (
        force_tls
        or service.startswith("https-")
        or service in {"ftps", "imaps", "pop3s", "smtps", "telnets"}
        or (service.startswith("ldap") and service.endswith("s"))
    )


def _hydra_prepare_credentials(
    inputs: dict[str, Any], tool, directory: Path
) -> tuple[str, tuple[str, ...], dict[str, Any] | list[dict[str, Any]]]:
    """Copy the pinned, bounded credential set into runner-owned private tmpfs."""
    values = _validate_hydra_inputs(inputs)
    paths: list[Path] = []
    evidence: dict[str, Any] | list[dict[str, Any]] = {}
    mode = values["credential_mode"]
    extra_count = len(values["extra_tries"]) if values["extra_tries"] != "none" else 0
    budget = values["max_attempts"]
    if budget < extra_count + 1:
        raise ValueError("Hydra max_attempts is below the selected extra-try budget")
    if mode == "oracle_sid_list":
        specs = _hydra_source_specs(inputs)
        pinned = values["credential_source_fingerprint"][0]
        rows = _hydra_source_text(specs[0][1], pinned)
        candidates = rows[:budget]
        if not candidates or any(not _HYDRA_USERNAME_RE.fullmatch(item) for item in candidates):
            raise ValueError("Hydra Oracle SID source contains an invalid entry")
        paths.append(_hydra_write_staged_file(directory, "oracle-sids.txt", candidates))
        args = ["-L", str(paths[-1])]
        evidence = [{key: value for key, value in pinned.items() if key != "source_id"}]
    elif mode == "proxy_url_list":
        specs = _hydra_source_specs(inputs)
        pinned = values["credential_source_fingerprint"][0]
        rows = _hydra_source_text(specs[0][1], pinned)
        urls = [_hydra_normalize_target_url(item) for item in rows]
        if urls != values["secondary_targets"] or len(urls) > budget:
            raise ValueError("Hydra proxy URL list changed or exceeds max_attempts")
        paths.append(_hydra_write_staged_file(directory, "proxy-urls.txt", rows))
        args = ["-L", str(paths[-1])]
        evidence = [{key: value for key, value in pinned.items() if key != "source_id"}]
    elif mode == "catalog_wordlist":
        info = _hydra_wordlist_info(tool)
        if not info:
            raise RuntimeError("Hydra's configured wordlist is missing or unsafe")
        source = Path(info["path"])
        import stat
        descriptor = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != info["size_bytes"]:
                raise ValueError("Hydra catalog wordlist changed after readiness check")
            digest = hashlib.sha256()
            total = 0
            rows = []
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                for line in stream:
                    total += len(line)
                    digest.update(line)
                    if len(rows) < max(1, budget - extra_count):
                        try:
                            candidate = line.rstrip(bytes((13, 10))).decode("utf-8")
                        except UnicodeDecodeError as exc:
                            raise ValueError("Hydra catalog wordlist must be UTF-8") from exc
                        if not candidate or any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
                            raise ValueError("Hydra catalog wordlist contains an invalid entry")
                        rows.append(candidate)
            if total != info["size_bytes"] or digest.hexdigest() != info["sha256"]:
                raise ValueError("Hydra catalog wordlist changed during staging")
        finally:
            os.close(descriptor)
        paths.append(_hydra_write_staged_file(directory, "passwords.txt", rows))
        args = ["-l", values["username"], "-P", str(paths[-1])]
        evidence = {key: value for key, value in info.items() if key != "path"}
    elif mode == "generated_mask":
        import itertools
        chars = _hydra_mask_characters(values["mask_charset"])
        candidates = []
        limit = max(1, budget - extra_count)
        for length in range(values["mask_min_length"], values["mask_max_length"] + 1):
            for parts in itertools.product(chars, repeat=length):
                candidates.append("".join(parts))
                if len(candidates) >= limit:
                    break
            if len(candidates) >= limit:
                break
        paths.append(_hydra_write_staged_file(directory, "passwords.txt", candidates))
        args = ["-l", values["username"], "-P", str(paths[-1])]
        evidence = {"kind": "generated_mask", "candidate_count": len(candidates)}
    elif mode == "ssh_private_key":
        field, source_id = _hydra_source_specs(inputs)[0]
        pinned = inputs["credential_source_fingerprint"][0]
        key_rows = _hydra_source_text(source_id, pinned)
        if pinned["size_bytes"] > 1024 * 1024:
            raise ValueError("Hydra SSH private key exceeds 1 MiB")
        key_path = _hydra_write_staged_file(directory, "ssh-key", key_rows)
        paths.append(key_path)
        paths.append(_hydra_write_staged_file(directory, "key-list.txt", [str(key_path)]))
        args = ["-l", values["username"], "-P", str(paths[-1])]
        evidence = [{key: value for key, value in pinned.items() if key != "source_id"}]
    elif mode in {"single_user_password_list", "user_list_password_list", "combo_file"}:
        specs = _hydra_source_specs(inputs)
        evidence_rows = inputs.get("credential_source_fingerprint", [])
        source_rows: dict[str, list[str]] = {}
        source_evidence: list[dict[str, Any]] = []
        for (field, source_id), pinned in zip(specs, evidence_rows, strict=False):
            rows = _hydra_source_text(source_id, pinned)
            source_rows[field] = rows
            source_evidence.append(
                {key: value for key, value in pinned.items() if key != "source_id"}
            )
        evidence = source_evidence
        if mode == "single_user_password_list":
            candidates = source_rows["password_source_id"][:budget - extra_count]
            paths.append(_hydra_write_staged_file(directory, "passwords.txt", candidates))
            args = ["-l", values["username"], "-P", str(paths[-1])]
        elif mode == "user_list_password_list":
            passwords = source_rows["password_source_id"]
            if len(passwords) + extra_count > budget:
                passwords = passwords[:budget - extra_count]
                user_limit = 1
            else:
                user_limit = max(1, budget // (len(passwords) + extra_count))
            users = source_rows["username_source_id"][:user_limit]
            if not users:
                raise ValueError("Hydra username source is empty")
            for username in users:
                if not _HYDRA_USERNAME_RE.fullmatch(username):
                    raise ValueError("Hydra username source contains an invalid entry")
            if len(users) * (len(passwords) + extra_count) > budget:
                raise ValueError("Hydra credential set exceeds max_attempts")
            paths.append(_hydra_write_staged_file(directory, "users.txt", users))
            paths.append(_hydra_write_staged_file(directory, "passwords.txt", passwords))
            args = ["-L", str(paths[0]), "-P", str(paths[1])]
        else:
            combos = source_rows["combo_source_id"]
            for combo in combos:
                if combo.count(":") != 1:
                    raise ValueError("Hydra combo rows must contain exactly one login/password delimiter")
                login, password = combo.split(":", 1)
                if not _HYDRA_USERNAME_RE.fullmatch(login) or not password:
                    raise ValueError("Hydra combo row contains an invalid credential")
            combos = combos[:budget // (1 + extra_count)]
            paths.append(_hydra_write_staged_file(directory, "combos.txt", combos))
            args = ["-C", str(paths[0])]
    else:
        raise ValueError("Hydra credential mode is unsupported")
    args.extend(["-t", "1", "-W", str(values["attempt_interval_s"]),
                 "-w", str(values["response_timeout_s"]),
                 "-c", str(values["attempt_interval_s"])])
    if values["ip_family"] == "ipv4":
        args.append("-4")
    elif values["ip_family"] == "ipv6":
        args.append("-6")
    if _hydra_service_uses_tls(values["service"], values["force_tls"]):
        args.append("-S")
    if values["user_order"]:
        args.append("-u")
    if values["stop_after_first_success"]:
        args.append("-f")
    if values["extra_tries"] != "none":
        args.extend(["-e", values["extra_tries"]])
    options = values["module_options"]
    module_option = None
    if values["service"] == "smb":
        if "smb_method" in options:
            module_option = options["smb_method"]
        else:
            components = []
            if "smb_scope" in options:
                components.append(options["smb_scope"].lower())
            if "smb_secret_type" in options:
                components.append(options["smb_secret_type"].lower())
            if "smb_dialect" in options:
                components.append(options["smb_dialect"].lower())
            if "smb_trusted_domain" in options:
                components.append("other_domain:" + options["smb_trusted_domain"])
            module_option = " ".join(components)
    elif values["service"] == "oracle-listener" and "oracle_listener_mode" in options:
        module_option = options["oracle_listener_mode"]
    elif values["service"] == "rtsp" and "rtsp_path" in options:
        module_option = options["rtsp_path"]
    elif values["service"] == "snmp" and options:
        snmp_parts = [str(options.get("snmp_version", 1))]
        if options.get("snmp_auth"):
            snmp_parts.append(options["snmp_auth"])
        if options.get("snmp_privacy"):
            snmp_parts.append(options["snmp_privacy"])
        snmp_parts.append("READ")
        module_option = ":".join(snmp_parts)
    if module_option is not None:
        args.extend(["-m", module_option])
    args.extend(["-s", str(values["port"]), values["service"]])
    if values["service"] == "http-proxy":
        args.append(options["http_proxy_destination_url"])
    if values["service"] in {"http-get-form", "http-post-form", "https-get-form", "https-post-form"}:
        marker = "F=" + options["http_failure_marker"] if "http_failure_marker" in options else "S=" + options["http_success_marker"]
        args.append(options["http_path"] + ":" + options["http_form_fields"] + ":" + marker)
    elif values["service"] == "smb2":
        if "smb2_workgroup" in options:
            args.append("workgroup:{" + options["smb2_workgroup"] + "}")
        if "smb2_netbios" in options:
            args.append("netbios:{" + options["smb2_netbios"] + "}")
        if "smb2_nthash" in options:
            args.append("nthash:" + ("true" if options["smb2_nthash"] else "false"))
    else:
        trailing = (
            "database", "oracle_sid", "auth_type", "ldap_dn_template",
            "ncp_context", "rdp_domain", "cvs_repository", "svn_repository",
            "firebird_database_path", "smtp_enum_command",
        )
        for field in trailing:
            if field in options:
                value = options[field]
                if field == "auth_type" and options.get("starttls"):
                    value = "TLS:" + value
                args.append(value)
        if options.get("starttls") and "auth_type" not in options:
            args.append("TLS")
        if options.get("cisco_initial_enter"):
            args.append("ENTER")
    return shlex.join(args), tuple(str(path) for path in paths), evidence




class _HydraCaptureCallback(Protocol):
    artifact_ref: dict[str, Any] | None
    context: dict[str, Any] | None
    proxy_effects: dict[str, Any] | None

    def __call__(self, payload: dict[str, Any]) -> str: ...


def _hydra_sensitive_output_handler(store, task, manifest, job_id: str) -> _HydraCaptureCallback:
    """Encrypt complete raw Hydra output before any JobStore line is published."""
    typed_capture: _HydraCaptureCallback

    def capture(payload: dict[str, Any]) -> str:
        import base64
        import json

        required = {"stdout", "stderr", "exit_code", "cancelled", "output_truncated"}
        if (not isinstance(payload, dict) or set(payload) != required
                or not isinstance(payload.get("stdout"), bytes)
                or not isinstance(payload.get("stderr"), bytes)):
            raise RuntimeError("Hydra sensitive output callback received an invalid payload")
        attempt_id = getattr(task, "_attempt_id", None)
        if not isinstance(attempt_id, str) or not attempt_id:
            raise RuntimeError("Hydra output encryption requires an active workflow attempt")
        attempt = store.workflow_attempt_context(attempt_id)
        if (not isinstance(attempt, dict)
                or attempt.get("attempt_id") != attempt_id
                or attempt.get("task_id") != task.id
                or attempt.get("target") != task.target):
            raise RuntimeError("Hydra output encryption context does not match the active task")
        raw = json.dumps({
            "format": "whaxon.hydra.raw-output.v1",
            "stdout_base64": base64.b64encode(payload["stdout"]).decode("ascii"),
            "stderr_base64": base64.b64encode(payload["stderr"]).decode("ascii"),
            "exit_code": payload.get("exit_code"),
            "cancelled": bool(payload.get("cancelled")),
            "output_truncated": bool(payload.get("output_truncated")),
        }, sort_keys=True, separators=(",", ":")).encode("ascii")
        from .sensitive_vault import SensitiveEvidenceVault

        vault = SensitiveEvidenceVault(store.path.parent / "sensitive-evidence")
        artifact = vault.store(
            raw, job_id=job_id, plan_id=attempt["plan_id"], task_id=attempt["task_id"],
            attempt_id=attempt["attempt_id"], target=attempt["target"],
            purpose="hydra-credential-audit", provider_id=manifest.provider_id,
            provider_version=manifest.provider_version,
            manifest_fingerprint=manifest.fingerprint,
        )
        secondary_urls = list(task.inputs.get("secondary_targets", []))
        proxy_effects = {
            "proxy_side_effects": bool(secondary_urls),
            "secondary_url_count": len(secondary_urls),
            "secondary_urls_sha256": hashlib.sha256(json.dumps(
                secondary_urls, ensure_ascii=True, separators=(",", ":")
            ).encode("ascii")).hexdigest(),
            "target_receipt_or_response_verified": False,
            "remote_request_status": "requested_unverified" if secondary_urls else "not_applicable",
        }
        context = {
            "job_id": job_id, "plan_id": attempt["plan_id"],
            "task_id": attempt["task_id"], "task_key": attempt.get("task_key"),
            "attempt_id": attempt["attempt_id"], "target": attempt["target"],
            "capability_id": task.capability_id, "purpose": "hydra-credential-audit",
            "provider_id": manifest.provider_id,
            "provider_version": manifest.provider_version,
            "manifest_fingerprint": manifest.fingerprint,
        }
        store.add_evidence(
            job_id, "sensitive_evidence", artifact["artifact_id"],
            path=artifact["path"],
            note=json.dumps({"artifact": artifact, "context": context,
                             "proxy_effects": proxy_effects},
                            sort_keys=True, separators=(",", ":")),
        )
        typed_capture.artifact_ref = artifact
        typed_capture.context = context
        typed_capture.proxy_effects = proxy_effects
        from ..adapters import get_adapter

        adapter = get_adapter("hydra")
        lines: list[tuple[str, str]] = []
        for stream in ("stdout", "stderr"):
            text = payload[stream].decode("utf-8", errors="replace")
            lines.extend((stream, line) for line in text.splitlines())
        findings = adapter.parse(lines, ctx={"target": task.target}) if adapter is not None else []
        for seq, finding in enumerate(findings):
            store.append_finding(job_id, finding, seq)
        capture_status = "truncated" if payload.get("output_truncated") else (
            "partial" if payload.get("cancelled") or payload.get("exit_code") != 0
            else "complete"
        )
        receipt_status = "unverified" if secondary_urls else "not_applicable"
        return ("hydra capture_status={} artifact={} ciphertext_sha256={} credential_findings={} "
                "exit_code={} proxy_side_effects={} secondary_url_count={} secondary_urls_sha256={} "
                "target_receipt={}").format(
            capture_status, artifact["artifact_id"], artifact["ciphertext_sha256"],
            len(findings), payload.get("exit_code"), proxy_effects["proxy_side_effects"],
            proxy_effects["secondary_url_count"], proxy_effects["secondary_urls_sha256"],
            receipt_status,
        )
    typed_capture = cast(_HydraCaptureCallback, capture)
    typed_capture.artifact_ref = None
    typed_capture.context = None
    typed_capture.proxy_effects = None
    return typed_capture

class CatalogAdapterProvider:
    """Resolve bound catalog tools and execute through ToolRunner.

    ToolRunner remains the sole execution path: scope checks, argv construction,
    process isolation, timeout handling, adapter parsing and evidence events
    are therefore shared with the existing CLI and UI.
    """

    def __init__(
        self, *, catalog, runner, store, registry: CapabilityRegistry,
        suppress_legacy_followup=None,
    ):
        self.catalog = catalog
        self.runner = runner
        self.store = store
        self.registry = registry
        self._suppress_legacy_followup = suppress_legacy_followup
        self._tool_by_provider: dict[str, str] = {}
        self._manifest_by_provider: dict[str, CapabilityManifest] = {}
        # A durable attempt is a correlation identity, never a retry token.
        # Keep a process-local fence as a second line of defense for callers
        # that accidentally invoke the same provider instance twice.
        self._durable_dispatch_lock = threading.Lock()
        self._durable_dispatches: set[str] = set()
        from ..adapters import get_adapter

        for tool in catalog.list():
            if (
                tool.id not in _CATALOG_TARGETS
                or getattr(tool, "transport", "cli") != "cli"
                or get_adapter(tool.id) is None
            ):
                continue
            provider_id = f"whaxon.adapter.{tool.id}"
            fixture = tool.id == "echo"
            hydra = tool.id == "hydra"
            wapiti = tool.id == "wapiti"
            wapiti_getcookie = tool.id == "wapiti_getcookie"
            if wapiti or wapiti_getcookie:
                from ..adapters.wapiti import (
                    WAPITI_GETCOOKIE_INPUT_SCHEMA,
                    WAPITI_INPUT_SCHEMA,
                )
                input_schema = (
                    WAPITI_INPUT_SCHEMA if wapiti else WAPITI_GETCOOKIE_INPUT_SCHEMA
                )
                # Empty inputs remain a valid backwards-compatible request for
                # the catalog default (scan / cookie capture respectively).
                input_schema = {**input_schema, "required": []}
            else:
                input_schema = _HYDRA_INPUT_SCHEMA if hydra else {
                    "type": "object", "properties": {}, "additionalProperties": False,
                }
            manifest = CapabilityManifest(
                capability_id=f"tool.{tool.id}",
                provider_id=provider_id,
                provider_version=_catalog_version(tool),
                transports=("local_process",),
                target_types=_CATALOG_TARGETS[tool.id],
                permissions=(
                    ("local.fixture",) if fixture
                    else ("network.credential_audit",) if hydra
                    else ("network.scan",)
                ),
                side_effects=(
                    ("local_process",) if fixture
                    else (
                        "network_traffic", "credential_attempts", "account_lockout_risk",
                        "remote_proxy_requests_unverified",
                    ) if hydra else ("network_traffic", "target_service_logs")
                ),
                impact="low" if fixture else "critical" if hydra else "moderate",
                scope_mode=(
                    "pinned_network"
                    if tool.id in _PINNED_TARGET_SCANNERS else "network"
                ),
                readiness="registered",
                timeout_s=300.0,
                input_schema=input_schema,
                output_schema={"type": "object"},
                limitations=(
                    (
                        "Direct service checks bind to one approved target and TCP port per task.",
                        "Credential inputs support catalog wordlists, one-user/password-list, user/password lists, combo files, generated masks, SSH private keys, and plan-pinned proxy URL lists.",
                        "Oracle SID enumeration uses a pinned SID list and is bounded by the approved attempt count.",
                        "Typed module options are schema-validated and mapped to argv; unknown or service-incompatible options fail closed.",
                        "HTTP proxy destinations are separately plan-bound, but proxy services with secondary targets are proposal/audit-only: execution fails closed because the local boundary cannot constrain requests issued by the remote proxy.",
                        "A receipt-capable proxy transport is required before proxy-side target effects can execute. Proxy URL enumeration and target receipt remain unqualified; upstream proxy credentials require a transport that does not expose secrets in argv.",
                        "Complete raw tool output is encrypted before job logging; success and terminal partial output require an audited local decrypt flow.",
                    ) if hydra else (
                        "Typed Wapiti scan options are schema-validated and mapped through the adapter; gated credentials and caller paths remain denied.",
                        "Wapiti getcookie stores captured cookie material only as encrypted sensitive evidence.",
                    ) if wapiti or wapiti_getcookie else (
                        "Catalog defaults only; dynamic command arguments are unsupported.",
                    )
                ) + (
                    "Requires a locally installed binary and exact scope/approval.",
                    "Zero exit status is not independent vulnerability verification.",
                ),
            )
            registry.register(manifest)
            self._tool_by_provider[provider_id] = tool.id
            self._manifest_by_provider[provider_id] = manifest

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        """Trusted in-process registrations, not arbitrary persisted manifests."""
        return tuple(
            self._manifest_by_provider[key]
            for key in sorted(self._manifest_by_provider)
        )

    def portfolio_inventory(self) -> list[dict]:
        """Account for EVERY catalog entry, including unsupported execution paths.

        This is read-only reconciliation. Presence in the catalog, a working
        adapter, or an installed executable never grants execution permission.
        """
        from ..adapters import get_adapter

        bound_ids = set(self._tool_by_provider.values())
        rows: list[dict[str, Any]] = []
        for tool in sorted(self.catalog.list(), key=lambda entry: entry.id):
            if tool.id in bound_ids:
                continue
            transport = getattr(tool, "transport", "cli")
            if transport != "cli":
                reason = "unsupported_transport"
            elif tool.id not in _CATALOG_TARGETS:
                reason = "not_admitted_for_engine_v2"
            elif get_adapter(tool.id) is None:
                reason = "no_supported_adapter"
            else:
                reason = "catalog_changed_requires_provider_reload"
            rows.append({
                "capability_id": f"tool.{tool.id}",
                "provider_id": None,
                "provider_version": None,
                "manifest_fingerprint": None,
                "transport": transport,
                "target_types": [],
                "registry_digest": self.registry.digest,
                "registered": False,
                "installed": _tool_available(tool) if transport == "cli" else False,
                "executable": False,
                "readiness": "unsupported",
                "reason": reason,
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
                "qualification_status": "not_qualified",
                "readiness_basis": "not_bound_or_not_admitted",
            })
        return rows

    def portfolio_audit(self) -> dict:
        """Read-only crosswalk of all catalog tools AND registered adapters.

        No binary execution, provider registration, approval, or new plugin
        loading is performed by this inspection.
        """
        from ..adapters import list_adapters

        catalog = {tool.id: tool for tool in self.catalog.list()}
        adapters = set(list_adapters())
        bound = set(self._tool_by_provider.values())
        rows: list[dict[str, Any]] = []
        for tool_id in sorted(set(catalog) | adapters):
            tool = catalog.get(tool_id)
            has_adapter = tool_id in adapters
            bound_provider_id = f"whaxon.adapter.{tool_id}"
            expected = self._manifest_by_provider.get(bound_provider_id)
            current = (
                next((
                    item for item in self.registry.list(expected.capability_id)
                    if item.provider_id == expected.provider_id
                    and item.provider_version == expected.provider_version
                ), None)
                if expected is not None else None
            )
            binding_current = (
                tool is not None
                and tool_id in bound
                and has_adapter
                and expected is not None
                and current is not None
                and current.fingerprint == expected.fingerprint
                and _catalog_version(tool) == expected.provider_version
                and getattr(tool, "transport", "cli") == "cli"
            )
            was_bound = tool_id in bound
            if tool is None:
                state = "adapter_only"
                reason = "adapter_not_in_catalog"
            elif was_bound and not binding_current:
                state = "stale_binding"
                reason = (
                    "registered_adapter_disappeared" if not has_adapter
                    else "catalog_contract_changed"
                    if expected is not None and _catalog_version(tool) != expected.provider_version
                    else "manifest_binding_mismatch"
                    if current is None or expected is None
                    or current.fingerprint != expected.fingerprint
                    else "unsupported_transport"
                )
            elif binding_current:
                state = "bound"
                reason = "registered_not_lab_verified"
            elif getattr(tool, "transport", "cli") != "cli":
                state = "unsupported_transport"
                reason = "requires_separate_transport_provider"
            elif tool_id not in _CATALOG_TARGETS:
                state = "not_admitted"
                reason = "no_engine_v2_execution_admission"
            elif not has_adapter:
                state = "catalog_only"
                reason = "no_registered_adapter"
            else:
                state = "unbound"
                reason = "catalog_or_binding_changed"
            rows.append({
                "tool_id": tool_id,
                "catalog_present": tool is not None,
                "adapter_registered": has_adapter,
                "transport": getattr(tool, "transport", None) if tool else None,
                "v2_provider_bound": binding_current,
                "binding_current": binding_current,
                "previously_bound": was_bound,
                "bound_provider_id": expected.provider_id if expected else None,
                "bound_manifest_fingerprint": expected.fingerprint if expected else None,
                "state": state,
                "reason": reason,
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
                "qualification_status": "not_qualified",
                "readiness_basis": "catalog_adapter_binding_audit_only",
            })
        summary = {state: sum(row["state"] == state for row in rows) for state in (
            "bound", "stale_binding", "catalog_only", "adapter_only",
            "not_admitted", "unsupported_transport", "unbound",
        )}
        return {
            "schema_version": "whaxon.portfolio-audit.v1",
            "catalog_count": len(catalog),
            "adapter_count": len(adapters),
            "rows": rows,
            "summary": summary,
            "execution_enabled_by_audit": False,
        }

    def inventory(self) -> list[dict]:
        """Live readiness is observational and never rewrites versioned manifests."""
        from ..adapters import get_adapter

        inventory = []
        for provider_id, expected in sorted(self._manifest_by_provider.items()):
            tool_id = self._tool_by_provider[provider_id]
            tool = self.catalog.get(tool_id)
            current = next((
                item for item in self.registry.list(expected.capability_id)
                if item.provider_id == provider_id
                and item.provider_version == expected.provider_version
            ), None)
            bound = current is not None and current.fingerprint == expected.fingerprint
            current_catalog = bool(
                tool is not None and _catalog_version(tool) == expected.provider_version
                and getattr(tool, "transport", "cli") == "cli"
            )
            installed = current_catalog and _tool_available(tool)
            adapter_present = get_adapter(tool_id) is not None
            executable = bound and installed and adapter_present
            # The getcookie output parser requires a sensitive-artifact handler,
            # but the current generic dispatcher does not supply one. Binary
            # presence must not advertise a usable evidence-capture capability.
            output_contract_available = True
            executable = executable and output_contract_available
            inventory.append({
                "capability_id": expected.capability_id,
                "provider_id": provider_id,
                "provider_version": expected.provider_version,
                "manifest_fingerprint": expected.fingerprint,
                "transport": "local_process",
                "target_types": list(expected.target_types),
                "registry_digest": self.registry.digest,
                "registered": bound,
                "installed": installed,
                "adapter_registered": adapter_present,
                "executable": executable,
                "readiness": (
                    "blocked" if not bound or not current_catalog or not adapter_present
                    or not output_contract_available
                    else "installed" if installed else "registered"
                ),
                "reason": (
                    "manifest_binding_mismatch" if not bound
                    else "catalog_changed_requires_reload" if not current_catalog
                    else "registered_adapter_disappeared" if not adapter_present
                    else "output_evidence_contract_not_wired" if not output_contract_available
                    else "installed_unverified" if installed
                    else "tool_or_required_data_not_installed"
                ),
                **({
                    # The execution wiring is complete, but qualification is
                    # still bounded until a real Wapiti lab run is recorded.
                    "implementation_status": "partial",
                    "input_contract": "typed_adapter_options",
                    "implementation_limitations": [
                        "Credential-bearing and caller-selected filesystem options remain fail-closed until managed secret/artifact handles are supplied."
                    ],
                } if tool_id in {"wapiti", "wapiti_getcookie"} else {}),
                "required_data": (
                    {key: value for key, value in _hydra_wordlist_info(tool).items()
                     if key != "path"} if tool is not None and tool.id == "hydra" else {}
                ),
                "credential_sources": (
                    _hydra_credential_sources_inventory()
                    if tool is not None and tool.id == "hydra" else []
                ),
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
                "qualification_status": "not_qualified",
                "readiness_basis": "catalog_contract_and_binary_presence_only",
            })
        return inventory

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        """Resolve only the locally bound manifest, never a stored imposter."""
        if not isinstance(task, WorkflowTask):
            raise TypeError("provider task must be a WorkflowTask")
        provider_id = f"whaxon.adapter.{task.capability_id.removeprefix('tool.')}"
        tool_id = self._tool_by_provider.get(provider_id)
        if tool_id == "hydra":
            _validate_hydra_inputs(task.inputs)
        elif tool_id == "wapiti":
            from ..adapters.wapiti import build_wapiti_args
            if task.inputs:
                build_wapiti_args(task.inputs, target=task.target)
        elif tool_id == "wapiti_getcookie":
            from ..adapters.wapiti import build_wapiti_getcookie_args
            if task.inputs:
                build_wapiti_getcookie_args(task.inputs)
        elif task.inputs:
            raise ValueError(
                "catalog adapter providers accept no dynamic inputs; use the approved catalog defaults"
            )
        expected = self._manifest_by_provider.get(provider_id)
        if expected is None or expected.capability_id != task.capability_id:
            raise CapabilityUnavailable(task.capability_id, ("no bound local adapter",))
        tool = self.catalog.get(self._tool_by_provider[provider_id])
        if tool is None or _catalog_version(tool) != expected.provider_version:
            raise CapabilityUnavailable(task.capability_id, (
                "catalog executable/argv changed since provider registration",))
        if getattr(tool, "transport", "cli") != "cli":
            raise CapabilityUnavailable(task.capability_id, ("local transport unavailable",))
        from ..adapters import get_adapter

        if get_adapter(tool.id) is None:
            raise CapabilityUnavailable(
                task.capability_id, ("bound tool adapter is no longer registered",),
            )
        target_type = _target_type(task.target)
        if tool.id == "ffuf" and target_type == "url" and urlsplit(task.target).query:
            raise CapabilityUnavailable(task.capability_id, (
                "ffuf target query is incompatible with the /FUZZ template",))
        resolution = self.registry.resolve(
            task.capability_id,
            CapabilityRequirements(
                transport="local_process",
                target_type=target_type,
                required_permissions=tuple(task.permissions),
                maximum_impact=task.impact,
                allowed_providers=(provider_id,),
                allowed_versions=(expected.provider_version,),
                allowed_fingerprints=(expected.fingerprint,),
                allowed_side_effects=expected.side_effects,
            ),
        )
        if resolution.manifest.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(task.capability_id, ("unbound provider manifest",))
        if require_installed and not _tool_available(tool):
            raise RuntimeError(f"required tool is not installed: {tool.id}")
        if require_installed and tool.id == "hydra":
            hydra_values = _validate_hydra_inputs(task.inputs)
            if hydra_values["credential_mode"] == "catalog_wordlist" and not _hydra_wordlist_info(tool):
                raise RuntimeError("Hydra default wordlist is missing or unsafe")
        return resolution

    async def dispatch(self, task: WorkflowTask, *, binding_manifest=None) -> dict:
        resolution = self.resolve_task(task, require_installed=True)
        expected = resolution.manifest
        if set(task.permissions) != set(expected.permissions) or task.impact != expected.impact:
            raise CapabilityUnavailable(task.capability_id, (
                "task permission/impact differs from the bound provider contract",))
        tool_id = self._tool_by_provider[expected.provider_id]
        # V2 attempts use a stable persisted job identity so a worker restart
        # can correlate a possibly-started external effect without replaying it.
        # Legacy/direct provider invocations retain their random job IDs.
        job_id = _provider_execution_job_id(task)
        durable_attempt = getattr(task, "_attempt_id", None) is not None
        if durable_attempt:
            # The persistent marker is written before the external effect. If
            # it already exists, this attempt has crossed the dispatch intent
            # boundary and must be reconciled, never run again. The optional
            # method keeps lightweight provider test doubles compatible while
            # real JobStore instances enforce the cross-process fence.
            is_marked = getattr(self.store, "is_engine_v2_execution_job", None)
            if callable(is_marked) and is_marked(job_id):
                raise RuntimeError(
                    "durable provider execution already exists; reconcile instead of replaying"
                )
            with self._durable_dispatch_lock:
                if job_id in self._durable_dispatches:
                    raise RuntimeError(
                        "durable provider execution already dispatched; reconcile instead of replaying"
                    )
                self._durable_dispatches.add(job_id)
        # Fail closed if the old Automator cannot be fenced. The fence must
        # happen before ToolRunner may publish any findings.
        if self._suppress_legacy_followup is not None:
            self._suppress_legacy_followup(job_id)
        self.store.mark_engine_v2_execution_job(
            job_id, binding_manifest or expected,
        )
        timeout_s = min(float(task.timeout_s), expected.timeout_s)
        if tool_id == "hydra":
            timeout_s = min(
                timeout_s, float(_validate_hydra_inputs(task.inputs)["max_runtime_s"])
            )
        # Give tools a private empty HOME instead of inheriting user config or
        # credentials from the server account. Keep it alive through process
        # exit and output collection.
        import tempfile

        hydra_values = _validate_hydra_inputs(task.inputs) if tool_id == "hydra" else {}
        wordlist_before = (
            _hydra_wordlist_info(self.catalog.get(tool_id))
            if tool_id == "hydra" and hydra_values["credential_mode"] == "catalog_wordlist" else {}
        )
        if tool_id == "hydra" and hydra_values["credential_mode"] == "catalog_wordlist" and not wordlist_before:
            raise RuntimeError("Hydra default wordlist is missing or unsafe")
        credential_stage_dir: Path | None = None
        credential_evidence: dict[str, Any] | list[dict[str, Any]] = {}
        hydra_output_handler = None
        with tempfile.TemporaryDirectory(prefix="whaxon-provider-home-") as isolated_home:
            extra_args = ""
            extra_readonly_paths: tuple[str, ...] = ()
            if tool_id == "hydra":
                credential_stage_dir = Path(
                    self.runner.create_provider_staging_dir(job_id, prefix="hydra")
                )
            try:
                if tool_id == "hydra":
                    if credential_stage_dir is None:
                        raise RuntimeError("Hydra staging directory was not created")
                    extra_args, extra_readonly_paths, credential_evidence = (
                        _hydra_prepare_credentials(
                            task.inputs, self.catalog.get(tool_id), credential_stage_dir,
                        )
                    )
                run_kwargs = {
                    "tool_id": tool_id,
                    "target": task.target,
                    "job_id": job_id,
                    "extra_args": extra_args,
                    "timeout_s": timeout_s,
                    "env": _provider_process_environment(isolated_home=isolated_home),
                    "phase": "workflow",
                    # Every catalog-backed process must carry the exact
                    # scheduler-owned task into the runner. Without this,
                    # non-Hydra tools could reach the low-level subprocess
                    # seam without per-attempt network confinement.
                    "task_context": task,
                }
                if tool_id == "hydra":
                    run_kwargs["extra_readonly_paths"] = extra_readonly_paths
                    hydra_output_handler = _hydra_sensitive_output_handler(
                        self.store, task, expected, job_id,
                    )
                    run_kwargs["sensitive_output_handler"] = hydra_output_handler
                elif tool_id == "wapiti":
                    from ..adapters.wapiti import build_wapiti_args
                    run_kwargs["extra_args"] = build_wapiti_args(
                        task.inputs or {}, target=task.target,
                    )
                elif tool_id == "wapiti_getcookie":
                    from ..adapters.wapiti import build_wapiti_getcookie_args
                    run_kwargs["extra_args"] = build_wapiti_getcookie_args(task.inputs or {})
                    from .sensitive_vault import SensitiveEvidenceVault
                    vault = SensitiveEvidenceVault(
                        Path(self.store.path).parent / "sensitive-evidence",
                    )
                    plan_id = getattr(task, "_plan_id", "")
                    attempt_id = getattr(task, "_attempt_id", "")
                    if not plan_id or not attempt_id:
                        raise RuntimeError("Wapiti cookie capture requires a scheduler-owned attempt")
                    def capture_cookie_artifact(raw: bytes) -> dict[str, Any]:
                        return vault.store(
                            raw, job_id=job_id, plan_id=plan_id, task_id=task.id,
                            attempt_id=attempt_id, target=task.target,
                            purpose="wapiti-cookie-capture",
                            provider_id=expected.provider_id,
                            provider_version=expected.provider_version,
                            manifest_fingerprint=expected.fingerprint,
                        )
                    run_kwargs["outfile_handler"] = capture_cookie_artifact
                # ``execute_catalog_tool`` is the hardened runner entry point.
                # Keep the older runner seam usable for qualified test doubles
                # and integrations that implement the same bounded keyword
                # contract through ``run_tool``. Real ToolRunner instances use
                # the catalog-specific path.
                execute_catalog_tool = getattr(self.runner, "execute_catalog_tool", None)
                if execute_catalog_tool is None:
                    execute_catalog_tool = self.runner.run_tool
                returned_id = await execute_catalog_tool(**run_kwargs)
            finally:
                if credential_stage_dir is not None:
                    shutil.rmtree(credential_stage_dir, ignore_errors=True)
        if returned_id != job_id:
            raise RuntimeError("provider runner returned a mismatched execution identity")
        if tool_id == "hydra" and hydra_values["credential_mode"] == "catalog_wordlist" and _hydra_wordlist_info(self.catalog.get(tool_id)) != wordlist_before:
            raise RuntimeError("Hydra wordlist changed during the credential audit")
        # EventBus persistence is scheduled onto the bound Core event loop.
        await asyncio.sleep(0)
        job = self.store.get(job_id)
        if job is None:
            raise RuntimeError(f"tool execution {job_id} did not persist a job record")
        if (
            job.get("id") != job_id
            or job.get("tool") != tool_id
            or job.get("target") != task.target
        ):
            raise RuntimeError("persisted provider job identity does not match dispatched task")
        if tool_id == "hydra" and job.get("status") == "failed":
            artifact_ref = getattr(hydra_output_handler, "artifact_ref", None)
            partial_context = getattr(hydra_output_handler, "context", None)
            if isinstance(artifact_ref, dict) and isinstance(partial_context, dict):
                if not self.store.record_terminal_partial_evidence_seal(
                    getattr(task, "_attempt_id", ""), job_id, artifact_ref, partial_context,
                ):
                    raise RuntimeError("could not seal terminal Hydra output evidence")
        if job.get("error") == "timeout":
            raise TimeoutError(f"{tool_id} exceeded {timeout_s:g}s")
        if job.get("status") != "finished" or job.get("exit_code") != 0:
            raise RuntimeError(
                f"{tool_id} failed (status={job.get('status')}, exit_code={job.get('exit_code')})"
            )
        findings = self.store.get_findings(job_id)
        if not isinstance(findings, list):
            raise RuntimeError("provider findings could not be verified in durable store")
        if not self.store.seal_engine_v2_provider_result(job_id):
            raise RuntimeError("could not seal complete provider output")
        return {
            "job_id": job_id,
            "tool_id": tool_id,
            "target": task.target,
            "exit_code": job["exit_code"],
            "duration_s": job.get("duration_s"),
            "findings": findings,
            "provider_id": expected.provider_id,
            "provider_version": expected.provider_version,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": "local_process",
            **({
                "credential_source": credential_evidence
            } if tool_id == "hydra" else {}),
        }


class SemanticOperationProvider:
    """Trusted V2 operation aliases around the existing local adapter bridge.

    The same ToolRunner, authorization, artifact store and parser still execute
    the task. A versioned semantic manifest is distinct from the legacy alias,
    so approvals can pin an operation independently of a tool's name.
    """

    def __init__(self, bridge: CatalogAdapterProvider, registry: CapabilityRegistry):
        self.bridge = bridge
        self.registry = registry
        self._operations: dict[str, tuple[CapabilityManifest, CapabilityManifest]] = {}
        for legacy in bridge.bindings():
            tool_id = bridge._tool_by_provider[legacy.provider_id]
            operation_id = SEMANTIC_OPERATION_IDS[tool_id]
            semantic = replace(
                legacy, capability_id=operation_id,
                limitations=(
                    *legacy.limitations,
                    "Semantic alias of the admitted catalog adapter; independent lab validation remains required.",
                ),
            )
            registry.register(semantic)
            self._operations[operation_id] = (semantic, legacy)

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return tuple(
            self._operations[key][0] for key in sorted(self._operations)
        )

    def _legacy_task(self, task: WorkflowTask) -> tuple[WorkflowTask, CapabilityManifest]:
        if not isinstance(task, WorkflowTask):
            raise TypeError("operation task must be a WorkflowTask")
        pair = self._operations.get(task.capability_id)
        if pair is None:
            raise CapabilityUnavailable(task.capability_id, ("unbound semantic operation",))
        semantic, legacy = pair
        return replace(task, capability_id=legacy.capability_id), semantic

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        original, expected = self._legacy_task(task)
        legacy_result = self.bridge.resolve_task(
            original, require_installed=require_installed,
        )
        registered = next((
            item for item in self.registry.list(task.capability_id)
            if item.provider_id == expected.provider_id
            and item.provider_version == expected.provider_version
        ), None)
        if registered is None or registered.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(
                task.capability_id, ("semantic provider manifest changed",),
            )
        if legacy_result.manifest.provider_id != expected.provider_id or (
            legacy_result.manifest.provider_version != expected.provider_version
        ):
            raise RuntimeError("semantic alias provider identity drift")
        return CapabilityResolution(
            manifest=expected, registry_digest=self.registry.digest,
            considered=len(self.registry.list(task.capability_id)),
            rejected=(),
        )

    async def dispatch(self, task: WorkflowTask) -> dict:
        resolved = self.resolve_task(task, require_installed=True)
        original, expected = self._legacy_task(task)
        # dataclasses.replace() does not copy scheduler-only execution context;
        # retain the attempt fence before the catalog bridge derives a job ID.
        for attribute in ("_attempt_id", "_provider_execution_id", "_plan_id"):
            if hasattr(task, attribute):
                object.__setattr__(original, attribute, getattr(task, attribute))
        result = await self.bridge.dispatch(original, binding_manifest=expected)
        legacy = self._operations[task.capability_id][1]
        if (
            result.get("provider_id") != legacy.provider_id
            or result.get("provider_version") != legacy.provider_version
            or result.get("manifest_fingerprint") != legacy.fingerprint
        ):
            raise RuntimeError("semantic adapter returned mismatched legacy identity")
        return {
            **result,
            "capability_id": expected.capability_id,
            "legacy_capability_id": legacy.capability_id,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolved.registry_digest,
        }

    def inventory(self) -> list[dict]:
        legacy_rows = {
            item["capability_id"]: item for item in self.bridge.inventory()
        }
        rows = []
        for operation_id, (semantic, legacy) in sorted(self._operations.items()):
            original = legacy_rows[legacy.capability_id]
            registered = any(
                current.provider_id == semantic.provider_id
                and current.provider_version == semantic.provider_version
                and current.fingerprint == semantic.fingerprint
                for current in self.registry.list(operation_id)
            )
            rows.append({
                **original,
                "capability_id": operation_id,
                "provider_id": semantic.provider_id,
                "manifest_fingerprint": semantic.fingerprint,
                "legacy_capability_id": legacy.capability_id,
                "semantic_operation": True,
                **({
                    "registered": False,
                    "executable": False,
                    "readiness": "blocked",
                    "reason": "semantic_manifest_binding_mismatch",
                } if not registered else {}),
            })
        return rows


class FindingVerificationProvider:
    """Run bounded vulnerability/observation checks as scheduler-owned V2 tasks.

    Only a stored V2 finding of the exact supported kind can enter its matching
    verifier. Probes reuse the existing bounded validators; each outbound
    request rechecks current scope and the exact URL path. Results are written
    to a separate V2 evidence job so sealed scanner findings remain immutable.
    """

    VERIFY = "tool.verify_sqli"
    RETEST = "tool.retest_sqli"
    VERIFY_XSS = "tool.verify_xss"
    RETEST_XSS = "tool.retest_xss"
    VERIFY_HTTP_OBSERVATION = "tool.verify_http_observation"
    RETEST_HTTP_OBSERVATION = "tool.retest_http_observation"
    VERIFY_CMDI = "tool.verify_cmdi"
    RETEST_CMDI = "tool.retest_cmdi"
    VERIFY_OPEN_PORT = "tool.verify_open_port"
    RETEST_OPEN_PORT = "tool.retest_open_port"
    VERIFY_TLS_OBSERVATION = "tool.verify_tls_observation"
    RETEST_TLS_OBSERVATION = "tool.retest_tls_observation"
    PROVIDER_ID = "whaxon.verifier.http"
    PROVIDER_VERSION = "v2-http-verifier.5"
    _KINDS = {
        VERIFY: frozenset({"sqli", "sql_injection"}),
        RETEST: frozenset({"sqli", "sql_injection"}),
        VERIFY_XSS: frozenset({"xss"}),
        RETEST_XSS: frozenset({"xss"}),
        VERIFY_HTTP_OBSERVATION: frozenset({"http_header_missing", "cookie_insecure"}),
        RETEST_HTTP_OBSERVATION: frozenset({"http_header_missing", "cookie_insecure"}),
        VERIFY_CMDI: frozenset({"command_injection"}),
        RETEST_CMDI: frozenset({"command_injection"}),
        VERIFY_OPEN_PORT: frozenset({"open_port"}),
        RETEST_OPEN_PORT: frozenset({"open_port"}),
        VERIFY_TLS_OBSERVATION: frozenset({"ssl_cert_invalid"}),
        RETEST_TLS_OBSERVATION: frozenset({"ssl_cert_invalid"}),
    }
    _VERIFY_ONLY = frozenset({
        VERIFY, VERIFY_XSS, VERIFY_HTTP_OBSERVATION,
        VERIFY_CMDI, VERIFY_OPEN_PORT, VERIFY_TLS_OBSERVATION,
    })
    _IP_OR_URL_CAPABILITIES = frozenset({
        VERIFY_OPEN_PORT, RETEST_OPEN_PORT,
        VERIFY_TLS_OBSERVATION, RETEST_TLS_OBSERVATION,
    })

    @classmethod
    def capability_for_finding(cls, mode: str, kind: str) -> str | None:
        """Return the single bounded verifier/retester for a finding kind."""
        if mode not in {"verify", "retest"} or not isinstance(kind, str):
            return None
        prefix = "tool.verify_" if mode == "verify" else "tool.retest_"
        matches = [
            capability_id
            for capability_id, kinds in cls._KINDS.items()
            if capability_id.startswith(prefix) and kind in kinds
        ]
        return matches[0] if len(matches) == 1 else None

    def __init__(self, *, store, registry, scope, authorize_task):
        self.store = store
        self.registry = registry
        self.scope = scope
        if not callable(authorize_task):
            raise TypeError("authorize_task must be callable")
        self.authorize_task = authorize_task
        self._validation_processes: dict[str, Any] = {}
        self._manifests = {}
        schema = {
            "type": "object",
            "properties": {
                "source_job_id": {"type": "string", "minLength": 12, "maxLength": 32},
                "finding_seq": {"type": "integer", "minimum": 0},
            },
            "required": ["source_job_id", "finding_seq"],
            "additionalProperties": False,
        }
        for capability_id, operation in (
            (self.VERIFY, "independent SQL injection verification"),
            (self.RETEST, "conservative SQL injection remediation retest"),
            (self.VERIFY_XSS, "independent reflected XSS verification"),
            (self.RETEST_XSS, "conservative reflected XSS remediation retest"),
            (self.VERIFY_HTTP_OBSERVATION, "HTTP header and cookie observation verification"),
            (self.RETEST_HTTP_OBSERVATION, "conservative HTTP header and cookie remediation retest"),
            (self.VERIFY_CMDI, "independent OS command injection verification"),
            (self.RETEST_CMDI, "conservative OS command injection remediation retest"),
            (self.VERIFY_OPEN_PORT, "independent TCP open-port observation verification"),
            (self.RETEST_OPEN_PORT, "conservative TCP open-port remediation retest"),
            (self.VERIFY_TLS_OBSERVATION, "independent TLS certificate observation verification"),
            (self.RETEST_TLS_OBSERVATION, "conservative TLS certificate remediation retest"),
        ):
            target_types = (
                ("ip", "url")
                if capability_id in self._IP_OR_URL_CAPABILITIES
                else ("url",)
            )
            side_effects = (
                ("bounded_tcp_probe", "target_service_logs")
                if capability_id in {self.VERIFY_OPEN_PORT, self.RETEST_OPEN_PORT}
                else ("bounded_tls_probe", "target_service_logs")
                if capability_id in {self.VERIFY_TLS_OBSERVATION, self.RETEST_TLS_OBSERVATION}
                else ("bounded_http_probe", "target_service_logs")
            )
            manifest = CapabilityManifest(
                capability_id=capability_id,
                provider_id=self.PROVIDER_ID,
                provider_version=self.PROVIDER_VERSION,
                transports=("local_process",),
                target_types=target_types,
                permissions=("network.verify",),
                side_effects=side_effects,
                impact="moderate",
                readiness="registered",
                timeout_s=75.0,
                input_schema=schema,
                output_schema={
                    "type": "object",
                    "required": ["job_id", "tool_id", "target", "exit_code", "status", "reason"],
                },
                limitations=(
                    f"Supports {operation} for sealed stored findings of its exact vulnerability kind only.",
                    "Uses bounded non-destructive probes; injection verification uses three baseline and three injected samples.",
                    "Accepts IP-literal targets only; hostname targets require a future pinned-address transport.",
                    "No payload supplied by the caller; redirects are blocked.",
                    "Retest may return still_vulnerable or inconclusive; it never infers fixed from missing proof.",
                ),
            )
            registry.register(manifest)
            self._manifests[capability_id] = manifest

    def bindings(self) -> tuple[CapabilityManifest, ...]:
        return tuple(self._manifests[key] for key in sorted(self._manifests))

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        import ipaddress
        from urllib.parse import urlsplit

        if not isinstance(task, WorkflowTask):
            raise TypeError("verification task must be a WorkflowTask")
        expected = self._manifests.get(task.capability_id)
        if expected is None:
            raise CapabilityUnavailable(task.capability_id, ("unsupported verification operation",))
        target_type = _target_type(task.target)
        if target_type not in expected.target_types:
            if expected.target_types == ("url",):
                raise ValueError("verification requires an absolute HTTP(S) URL")
            raise ValueError("verification requires an IP literal or IP-literal HTTP(S) URL")
        if target_type == "url":
            try:
                target_url = urlsplit(task.target)
                if target_url.scheme.lower() not in {"http", "https"}:
                    raise ValueError
                if target_url.username is not None or target_url.password is not None:
                    raise ValueError
                if not target_url.hostname or "%" in target_url.hostname:
                    raise ValueError
                ipaddress.ip_address(target_url.hostname)
                _ = target_url.port
            except (ValueError, TypeError):
                raise ValueError(
                    "verification requires an HTTP(S) URL with an IP literal; "
                    "hostname targets are disabled to prevent DNS rebinding"
                ) from None
        else:
            try:
                ipaddress.ip_address(task.target.strip("[]"))
            except ValueError:
                raise ValueError(
                    "verification requires an IP literal; "
                    "hostname targets are disabled to prevent DNS rebinding"
                ) from None
        if (
            not isinstance(task.inputs, dict)
            or set(task.inputs) != {"source_job_id", "finding_seq"}
            or not isinstance(task.inputs.get("source_job_id"), str)
            or not re.fullmatch(r"[A-Fa-f0-9-]{12,36}", task.inputs["source_job_id"])
            or type(task.inputs.get("finding_seq")) is not int
            or task.inputs["finding_seq"] < 0
        ):
            raise ValueError("verification inputs must pin a stored job and finding sequence")
        current = next((item for item in self.registry.list(task.capability_id)
                        if item.provider_id == expected.provider_id
                        and item.provider_version == expected.provider_version), None)
        if current is None or current.fingerprint != expected.fingerprint:
            raise CapabilityUnavailable(task.capability_id, ("verification manifest binding changed",))
        self._source_finding(task)
        return self.registry.resolve(
            task.capability_id,
            CapabilityRequirements(
                transport="local_process",
                target_type=target_type,
                required_permissions=tuple(task.permissions),
                maximum_impact=task.impact,
                allowed_providers=(expected.provider_id,),
                allowed_versions=(expected.provider_version,),
                allowed_fingerprints=(expected.fingerprint,),
                allowed_side_effects=expected.side_effects,
            ),
        )

    def _source_finding(self, task: WorkflowTask):
        source_job_id = task.inputs["source_job_id"]
        source_seq = task.inputs["finding_seq"]
        source_job = self.store.get(source_job_id)
        source_findings = self.store.get_findings(source_job_id)
        if (
            source_job is None or source_job.get("status") != "finished"
            or source_job.get("exit_code") != 0 or source_job.get("target") != task.target
            or not self.store.is_engine_v2_execution_job(source_job_id)
            or not self.store.has_valid_workflow_evidence_seal(source_job_id)
            or source_findings is None
        ):
            raise ValueError("verification source must be a successful, same-target V2 job")
        selected = next((item for item in source_findings if item.get("seq") == source_seq), None)
        if selected is None or selected.get("kind") not in self._KINDS[task.capability_id]:
            raise ValueError("verification source kind does not match the selected verifier")
        verify_capability = {
            self.RETEST: self.VERIFY,
            self.RETEST_XSS: self.VERIFY_XSS,
            self.RETEST_HTTP_OBSERVATION: self.VERIFY_HTTP_OBSERVATION,
            self.RETEST_CMDI: self.VERIFY_CMDI,
            self.RETEST_OPEN_PORT: self.VERIFY_OPEN_PORT,
            self.RETEST_TLS_OBSERVATION: self.VERIFY_TLS_OBSERVATION,
        }.get(task.capability_id)
        if verify_capability and (
            source_job.get("tool") != verify_capability.removeprefix("tool.")
            or selected.get("verification_status") != "verified"
            or selected.get("verified_by") != "engine-v2"
        ):
            raise ValueError("retest requires a prior V2 verified finding")
        return source_job, selected

    async def dispatch(self, task: WorkflowTask) -> dict:
        import time
        from urllib.parse import urlsplit

        resolution = self.resolve_task(task, require_installed=True)
        expected = resolution.manifest
        if task.impact != expected.impact or set(task.permissions) != set(expected.permissions):
            raise CapabilityUnavailable(task.capability_id, ("task permission/impact differs from verifier contract",))
        source_job_id = task.inputs["source_job_id"]
        source_seq = task.inputs["finding_seq"]
        _, selected = self._source_finding(task)
        plan_id = getattr(task, "_plan_id", None)
        if not isinstance(plan_id, str) or not plan_id:
            raise ValueError("verification task is not bound to a persisted workflow plan")

        selected_kind = selected.get("kind")
        selected_data = selected.get("data") if isinstance(selected.get("data"), dict) else {}
        target_type = _target_type(task.target)
        if target_type == "url":
            target_parts = urlsplit(task.target)
            target_host = target_parts.hostname
            if target_host is None:
                raise ValueError("verification requires an absolute HTTP(S) target")
            origin = (target_parts.scheme.lower(), target_host.lower(), target_parts.port, target_parts.path)
            validator_target_url = task.target
        else:
            target_host = ipaddress.ip_address(task.target.strip("[]")).compressed
            bracketed_host = f"[{target_host}]" if ":" in target_host else target_host
            origin = None
            if selected_kind == "open_port":
                obs_port = selected_data.get("port")
                if type(obs_port) is not int or not 1 <= obs_port <= 65535:
                    raise ValueError("open_port finding has no valid TCP port")
                validator_target_url = f"http://{bracketed_host}:{obs_port}/"
            elif selected_kind == "ssl_cert_invalid":
                raw_port = selected_data.get("port")
                obs_port = raw_port if type(raw_port) is int and 1 <= raw_port <= 65535 else 443
                validator_target_url = f"https://{bracketed_host}:{obs_port}/"
            else:
                raise ValueError("verification requires an absolute HTTP(S) target")

        validation_cancelled = threading.Event()

        def authorize_probe(url: str) -> bool:
            if validation_cancelled.is_set():
                return False
            try:
                parsed = urlsplit(url)
                request_host = parsed.hostname
                if request_host is None:
                    return False
                if (
                    parsed.username is not None
                    or parsed.password is not None
                    or parsed.fragment
                ):
                    return False
                if selected_kind == "open_port":
                    expected_port = selected_data.get("port")
                    if (
                        type(expected_port) is not int
                        or not 1 <= expected_port <= 65535
                        or parsed.scheme.lower() not in {"http", "https"}
                        or request_host.lower() != target_host.lower()
                        or parsed.port != expected_port
                        or parsed.path != "/"
                        or parsed.query
                    ):
                        return False
                elif selected_kind == "ssl_cert_invalid":
                    raw_port = selected_data.get("port")
                    expected_port = (
                        raw_port if type(raw_port) is int and 1 <= raw_port <= 65535 else 443
                    )
                    effective_port = parsed.port if parsed.port is not None else 443
                    if (
                        parsed.scheme.lower() != "https"
                        or request_host.lower() != target_host.lower()
                        or effective_port != expected_port
                        or parsed.path != "/"
                        or parsed.query
                    ):
                        return False
                else:
                    request_origin = (parsed.scheme.lower(), request_host.lower(), parsed.port, parsed.path)
                    if request_origin != origin:
                        return False
                    if (
                        selected_kind in {"http_header_missing", "cookie_insecure"}
                        and parsed.query
                    ):
                        return False
                if self.authorize_task(plan_id, task) is not True:
                    return False
                if validation_cancelled.is_set():
                    return False
                self.scope.load()
                if validation_cancelled.is_set():
                    return False
                scope_allowed = self.scope.check_for_execution(url).allowed is True
                return not validation_cancelled.is_set() and scope_allowed
            except (AttributeError, TypeError, ValueError, RuntimeError):
                return False

        from .findings import Finding

        finding = Finding(
            kind=selected["kind"], severity=selected["severity"],
            source=selected["source"], data=selected["data"],
            raw_line=selected["raw_line"], remediation=selected.get("remediation", ""),
            impact=selected.get("impact", ""), cvss=selected.get("cvss"),
            cwe=selected.get("cwe", ""), references=tuple(selected.get("references") or ()),
            lookup_hint=selected.get("lookup_hint", ""),
            request_context=selected.get("request_context", {}),
        )
        evidence_job_id = _provider_execution_job_id(task)
        if self.store.get(evidence_job_id) is not None:
            raise RuntimeError("verification evidence id collision")
        self.store.create(evidence_job_id)
        if not self.store.set_started(
            evidence_job_id, task.capability_id.removeprefix("tool."), task.target,
        ):
            raise RuntimeError("could not start verification evidence job")
        self.store.mark_engine_v2_execution_job(evidence_job_id, expected)
        started = time.monotonic()

        context = multiprocessing.get_context("spawn")
        parent_connection, child_connection = context.Pipe(duplex=True)
        validation_process = context.Process(
            target=_finding_verification_process,
            args=(
                child_connection,
                str(Path(__file__).resolve().parents[1] / "data" / "payloads"),
                {
                    "kind": finding.kind, "severity": finding.severity,
                    "source": finding.source, "data": finding.data,
                    "raw_line": finding.raw_line,
                    "remediation": finding.remediation, "impact": finding.impact,
                    "cvss": finding.cvss, "cwe": finding.cwe,
                    "references": tuple(finding.references),
                    "lookup_hint": finding.lookup_hint,
                    "request_context": finding.request_context,
                },
                validator_target_url,
                task.capability_id not in self._VERIFY_ONLY,
            ),
            daemon=True,
            name=f"whaxon-verifier-{evidence_job_id}",
        )
        try:
            validation_process.start()
        except Exception:
            parent_connection.close()
            raise
        finally:
            child_connection.close()
        self._validation_processes[evidence_job_id] = validation_process
        try:
            # The validator blocks in urllib inside its own process. All
            # authorization decisions still run here, where live scope and
            # approval state are available to the scheduler.
            while True:
                if parent_connection.poll():
                    message = parent_connection.recv()
                    if message[0] == "authorize":
                        try:
                            allowed = authorize_probe(message[1]) is True
                        except Exception:
                            allowed = False
                        parent_connection.send(("authorized", allowed))
                    elif message[0] == "result":
                        status, reason = message[1], message[2]
                        break
                    elif message[0] == "error":
                        raise RuntimeError(
                            f"verification worker failed: {message[1]}: {message[2]}"
                        )
                    else:
                        raise RuntimeError("verification worker returned an invalid message")
                elif not validation_process.is_alive():
                    if parent_connection.poll():
                        continue
                    raise RuntimeError("verification worker exited without a result")
                await asyncio.sleep(0.01)
            reason = str(reason)[:2000]
            finding_data = finding.data if isinstance(finding.data, dict) else {}
            finding_ctx = finding.request_context if isinstance(finding.request_context, dict) else {}
            raw_param = (
                finding_data.get("parameter")
                if isinstance(finding_data.get("parameter"), str) and finding_data.get("parameter")
                else finding_ctx.get("parameter")
                if isinstance(finding_ctx.get("parameter"), str)
                else ""
            )
            if finding.kind == "http_header_missing":
                observation_details: dict[str, Any] = {"header": finding_data.get("header")}
            elif finding.kind == "cookie_insecure":
                observation_details = {
                    "cookie": finding_data.get("cookie"),
                    "missing": finding_data.get("missing"),
                }
            elif finding.kind == "open_port":
                observation_details = {
                    "port": finding_data.get("port"),
                    "protocol": finding_data.get("protocol") or "tcp",
                }
            elif finding.kind == "ssl_cert_invalid":
                raw_tls_port = finding_data.get("port")
                observation_details = {
                    "host": finding_data.get("host") or target_host,
                    "port": (
                        raw_tls_port
                        if type(raw_tls_port) is int and 1 <= raw_tls_port <= 65535
                        else 443
                    ),
                }
            elif raw_param:
                observation_details = {"parameter": raw_param}
            else:
                observation_details = {}
            evidence_request_context = (
                {}
                if finding.kind in {"open_port", "ssl_cert_invalid"}
                else {
                    "method": "GET",
                    "url": task.target,
                    "parameter": raw_param,
                }
            )
            evidence = Finding(
                kind=finding.kind,
                severity=finding.severity,
                source="engine-v2-verifier",
                data={
                    **observation_details,
                    "source_job_id": source_job_id,
                    "source_finding_seq": source_seq,
                    "operation": task.capability_id,
                    "status": status,
                    "reason": reason,
                },
                raw_line=f"{task.capability_id}: {status}: {reason}",
                request_context=evidence_request_context,
            )
            self.store.append_line(evidence_job_id, "stdout", evidence.raw_line)
            self.store.append_finding(evidence_job_id, evidence, 0)
            self.store.update_verification(
                evidence_job_id, 0, status, by="engine-v2", reason=reason,
            )
            if not self.store.set_finished(
                evidence_job_id, 0, time.monotonic() - started,
            ):
                raise RuntimeError("could not finish verification evidence job")
            if not self.store.seal_engine_v2_provider_result(evidence_job_id):
                raise RuntimeError("could not seal complete verification output")
        except asyncio.CancelledError:
            # A blocked urllib request cannot be interrupted by cancelling a
            # thread. The isolated verifier process is terminated immediately;
            # the process group/socket boundary prevents later probes.
            validation_cancelled.set()
            await _stop_validation_process(validation_process)
            try:
                self.store.set_failed(
                    evidence_job_id,
                    "verification provider cancelled before sealing evidence",
                )
            except Exception:
                # Preserve scheduler cancellation if persistence is unavailable.
                pass
            raise
        except Exception as exc:
            await _stop_validation_process(validation_process)
            self.store.set_failed(
                evidence_job_id,
                f"verification provider stopped before sealing evidence: {type(exc).__name__}",
            )
            raise
        finally:
            parent_connection.close()
            await asyncio.to_thread(validation_process.join, 0.5)
            if validation_process.is_alive():
                await _stop_validation_process(validation_process)
            self._validation_processes.pop(evidence_job_id, None)
        return {
            "job_id": evidence_job_id,
            "tool_id": task.capability_id.removeprefix("tool."),
            "target": task.target,
            "exit_code": 0,
            "status": status,
            "reason": reason,
            "provider_id": expected.provider_id,
            "provider_version": expected.provider_version,
            "manifest_fingerprint": expected.fingerprint,
            "registry_digest": resolution.registry_digest,
            "transport": "local_process",
        }

    def inventory(self) -> list[dict]:
        return [
            {
                "capability_id": manifest.capability_id,
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
                "transport": "in_process_http",
                "target_types": list(manifest.target_types),
                "registry_digest": self.registry.digest,
                "registered": True,
                "installed": True,
                "executable": True,
                "readiness": "registered",
                "reason": "bounded_verifier_requires_scope_and_exact_approval",
                "authorization_required": True,
                "smoke_tested": False,
                "lab_validated": False,
                "end_to_end_verified": False,
            }
            for manifest in self.bindings()
        ]


class ProviderContract(Protocol):
    """Trusted in-process provider interface; manifests alone cannot execute."""

    def bindings(self) -> tuple[CapabilityManifest, ...]: ...

    def resolve_task(
        self, task: WorkflowTask, *, require_installed: bool = False,
    ) -> Any: ...

    async def dispatch(self, task: WorkflowTask) -> dict: ...

    def inventory(self) -> list[dict]: ...


class BoundProviderRouter:
    """Capability-to-provider routing without coupling the scheduler to tools.

    Only explicitly constructed, trusted provider adapters may register.
    Persisted manifests alone never create dispatchable providers. A capability
    must have exactly one bound execution implementation; ambiguity fails closed.
    """

    def __init__(self, providers=(), *, preferred_providers=None):
        # Multiple providers for an operation require an explicit, trusted
        # deployment choice. Never silently switch the implementation after
        # authorization simply because a new provider was registered.
        self._preferred: dict[str, str] = dict(preferred_providers or {})
        if not all(
            isinstance(capability, str) and capability
            and isinstance(provider_id, str) and provider_id
            for capability, provider_id in self._preferred.items()
        ):
            raise ValueError("preferred provider map requires non-empty identities")
        self._routes: dict[str, ProviderContract] = {}
        self._providers: list[ProviderContract] = []
        self._bindings: dict[str, CapabilityManifest] = {}
        self._alternatives: dict[str, set[str]] = {}
        self._contracts: dict[str, CapabilityManifest] = {}
        for provider in providers:
            self.register(provider)

    def register(self, provider: ProviderContract) -> None:
        if not all(callable(getattr(provider, name, None)) for name in (
            "bindings", "resolve_task", "dispatch", "inventory",
        )):
            raise TypeError("provider must implement the bound provider contract")
        manifests = tuple(provider.bindings())
        # A catalog may contain zero admitted capabilities; still expose its
        # unsupported entries through the inventory without enabling them.
        seen: set[str] = set()
        for manifest in manifests:
            if not isinstance(manifest, CapabilityManifest):
                raise TypeError("provider binding must be a CapabilityManifest")
            capability = manifest.capability_id
            if capability in seen:
                raise ValueError(f"ambiguous bound capability: {capability}")
            existing = self._contracts.get(capability)
            if existing is not None:
                if (
                    capability not in self._preferred
                    or existing.provider_id == manifest.provider_id
                ):
                    raise ValueError(f"ambiguous bound capability: {capability}")
                # Same identity string is not proof of equivalent semantics.
                # Enforce the operation's typed/effect contract at admission,
                # while allowing providers to differ in transport/readiness.
                contract_fields = (
                    "input_schema", "output_schema", "permissions",
                    "side_effects", "impact", "target_types",
                    "protocols", "auth_methods",
                )
                if any(
                    getattr(existing, field) != getattr(manifest, field)
                    for field in contract_fields
                ):
                    raise ValueError(
                        f"incompatible providers for capability: {capability}"
                    )
            seen.add(capability)
        for manifest in manifests:
            capability = manifest.capability_id
            self._contracts.setdefault(capability, manifest)
            self._alternatives.setdefault(capability, set()).add(manifest.provider_id)
            selected = self._preferred.get(capability)
            if selected is None or selected == manifest.provider_id:
                self._routes[capability] = provider
                self._bindings[capability] = manifest
        self._providers.append(provider)

    def manifest_for(self, capability_id: str) -> CapabilityManifest:
        """Select only the explicitly trusted and bound provider manifest."""
        manifest = self._bindings.get(capability_id)
        selected = self._preferred.get(capability_id)
        if manifest is None:
            reason = (
                "preferred execution provider is not registered"
                if selected else "no trusted execution provider"
            )
            raise CapabilityUnavailable(capability_id, (reason,))
        if selected and manifest.provider_id != selected:
            raise CapabilityUnavailable(
                capability_id, ("preferred execution provider is not registered",),
            )
        return manifest

    def plan_binding_valid(self, task: WorkflowTask, metadata: dict) -> bool:
        """Require immutable-plan provider pinning for interchangeable adapters.

        Adding a second implementation later must not change an already
        approved plan's execution identity.
        """
        options = self._alternatives.get(task.capability_id, set())
        if not isinstance(metadata, dict):
            return False
        # Only an absent field means an old plan. An explicit null or
        # malformed binding is not a legitimate legacy-compatibility signal.
        has_bindings = "provider_bindings" in metadata
        bindings = metadata.get("provider_bindings")
        # Historical plans may lack provider pins while a capability has one
        # trusted implementation. New explicitly pinned plans must always
        # retain their exact approved provider identity, even if registration
        # changes leave only one implementation installed.
        if not has_bindings:
            # Newly introduced operation-level identities always need a
            # pinned provider, even when today's registry has one candidate.
            return len(options) == 1 and task.capability_id.startswith("tool.")
        if not isinstance(bindings, dict):
            return False
        expected = bindings.get(task.id)
        if not isinstance(expected, dict):
            return False
        try:
            manifest = self.manifest_for(task.capability_id)
        except CapabilityUnavailable:
            return False
        return (
            expected.get("provider_id") == manifest.provider_id
            and expected.get("provider_version") == manifest.provider_version
            and expected.get("manifest_fingerprint") == manifest.fingerprint
        )

    def resolve_task(self, task: WorkflowTask, *, require_installed: bool = False):
        if not isinstance(task, WorkflowTask):
            raise TypeError("provider task must be a WorkflowTask")
        manifest = self.manifest_for(task.capability_id)
        try:
            validate_instance(manifest.input_schema, task.inputs, path="task.inputs")
        except SchemaContractError as exc:
            raise CapabilityUnavailable(
                task.capability_id,
                (f"task inputs violate the selected provider contract: {exc}",),
            ) from exc
        provider = self._routes[task.capability_id]
        resolution = provider.resolve_task(task, require_installed=require_installed)
        if resolution.manifest.fingerprint != manifest.fingerprint:
            raise RuntimeError("selected provider binding changed")
        return resolution

    async def dispatch(self, task: WorkflowTask) -> dict:
        # Resolver rechecks the actual provider readiness and manifest binding.
        resolution = self.resolve_task(task, require_installed=True)
        provider = self._routes[task.capability_id]
        result = await provider.dispatch(task)
        if not isinstance(result, dict):
            raise RuntimeError("provider dispatch must return a typed result object")
        if result.get("provider_id") != resolution.manifest.provider_id or (
            result.get("provider_version") != resolution.manifest.provider_version
            or result.get("manifest_fingerprint") != resolution.manifest.fingerprint
        ):
            raise RuntimeError("provider result identity does not match resolved manifest")
        # Evidence stores add observation sequence, enrichment and
        # verification fields after the provider has produced each finding.
        # Those WHAXON-owned fields are not provider output, so validate a
        # detached provider-contract view while preserving the persisted
        # result unchanged for reports and callers.
        evidence_metadata = {
            "seq", "enrichment", "verification_status", "verified_by",
            "verification_reason", "proof",
        }
        contract_result = dict(result)
        findings = contract_result.get("findings")
        if isinstance(findings, list):
            contract_result["findings"] = [
                {
                    key: value for key, value in finding.items()
                    if key not in evidence_metadata
                }
                if isinstance(finding, dict) else finding
                for finding in findings
            ]
        try:
            validate_instance(
                resolution.manifest.output_schema, contract_result,
                path="provider.result",
            )
        except SchemaContractError as exc:
            # Dispatch has crossed the effect boundary. The scheduler records
            # this provider failure as uncertain and requires reconciliation.
            raise RuntimeError(
                f"provider result violates its declared output contract: {exc}",
            ) from exc
        return result

    def operation_reconciliation(self) -> list[dict]:
        """Inventory trusted capability bindings, including unselected options.

        This is not an admission or execution operation. It distinguishes the
        selected in-process provider from other compatible but unselected
        bindings. A persisted manifest alone is never an execution option.
        """
        rows: list[dict] = []
        for capability_id in sorted(self._alternatives):
            selected = self._bindings.get(capability_id)
            preferred = self._preferred.get(capability_id)
            for provider_id in sorted(self._alternatives[capability_id]):
                is_selected = (
                    selected is not None
                    and selected.provider_id == provider_id
                    and (preferred is None or preferred == provider_id)
                )
                rows.append({
                    "capability_id": capability_id,
                    "provider_id": provider_id,
                    "selected": is_selected,
                    "selection_status": (
                        "selected" if is_selected else "unselected"
                    ),
                    "selection_explicit": preferred is not None,
                    "manifest_fingerprint": (
                        selected.fingerprint if is_selected and selected is not None else None
                    ),
                    "authorization_required": True,
                    "smoke_tested": False,
                    "lab_validated": False,
                    "end_to_end_verified": False,
                })
            if preferred and preferred not in self._alternatives[capability_id]:
                rows.append({
                    "capability_id": capability_id,
                    "provider_id": preferred,
                    "selected": False,
                    "selection_status": "preferred_provider_missing",
                    "selection_explicit": True,
                    "manifest_fingerprint": None,
                    "authorization_required": True,
                    "smoke_tested": False,
                    "lab_validated": False,
                    "end_to_end_verified": False,
                })
        for capability_id, provider_id in sorted(self._preferred.items()):
            if capability_id not in self._alternatives:
                rows.append({
                    "capability_id": capability_id,
                    "provider_id": provider_id,
                    "selected": False,
                    "selection_status": "preferred_provider_missing",
                    "selection_explicit": True,
                    "manifest_fingerprint": None,
                    "authorization_required": True,
                    "smoke_tested": False,
                    "lab_validated": False,
                    "end_to_end_verified": False,
                })
        return rows

    def portfolio_audit(self) -> dict:
        """Aggregate read-only provider inventories without enabling adapters."""
        audits = []
        for provider in self._providers:
            optional_audit = getattr(provider, "portfolio_audit", None)
            if callable(optional_audit):
                audits.append(optional_audit())
        capability_providers = self._capability_provider_report()
        if len(audits) == 1:
            return {
                **audits[0],
                "operation_bindings": self.operation_reconciliation(),
                "capability_providers": capability_providers,
                "execution_enabled_by_audit": False,
            }
        return {
            "schema_version": "whaxon.portfolio-audit.v1",
            "provider_audits": audits,
            **({"operation_bindings": self.operation_reconciliation()} if audits else {}),
            "capability_providers": capability_providers,
            "execution_enabled_by_audit": False,
        }

    def _capability_provider_report(self) -> list[dict]:
        """Join immutable provider contracts to current readiness, read-only."""
        rows: list[dict] = []
        for provider in self._providers:
            live_rows = provider.inventory()
            live_by_identity = {
                (
                    item.get("capability_id"), item.get("provider_id"),
                    item.get("provider_version"),
                ): item
                for item in live_rows
                if isinstance(item, dict)
            }
            for manifest in provider.bindings():
                live = live_by_identity.get((
                    manifest.capability_id, manifest.provider_id,
                    manifest.provider_version,
                ), {})
                if live.get("executable") is True:
                    state = "executable"
                elif live.get("registered") is False:
                    state = "binding_mismatch"
                elif live.get("installed") is False:
                    state = "registered_not_installed"
                else:
                    state = "registered"
                rows.append({
                    "capability_id": manifest.capability_id,
                    "provider_id": manifest.provider_id,
                    "provider_version": manifest.provider_version,
                    "manifest_fingerprint": manifest.fingerprint,
                    "manifest": manifest.to_dict(),
                    "declared_readiness": manifest.readiness,
                    "live_readiness": live.get("readiness", "unknown"),
                    "state": state,
                    "reason": live.get("reason", "live_readiness_unreported"),
                    "installed": live.get("installed") is True,
                    "executable": live.get("executable") is True,
                    # Preserve the qualification boundary in the client-facing
                    # projection.  Inventory already distinguishes binary
                    # presence from qualification; dropping these fields here
                    # made API/CLI/UI consumers unable to make the same safe
                    # decision as the provider inventory.
                    "qualification_status": live.get(
                        "qualification_status", "not_qualified",
                    ),
                    "readiness_basis": live.get(
                        "readiness_basis", "live_readiness_unreported",
                    ),
                    "smoke_tested": live.get("smoke_tested") is True,
                    "lab_validated": live.get("lab_validated") is True,
                    "end_to_end_verified": live.get("end_to_end_verified") is True,
                    "authorization_required": True,
                    "execution_enabled_by_audit": False,
                })
        return sorted(
            rows, key=lambda row: (
                row["capability_id"], row["provider_id"], row["provider_version"],
            ),
        )

    def inventory(self) -> list[dict]:
        """Report deployable routing, not just independently installed providers.

        Multiple trusted providers can individually be installed while only one
        is eligible to execute a capability. Surface that distinction for the
        Core/API/CLI clients, without modifying provider-owned readiness data.
        """
        rows: list[dict] = []
        for provider in self._providers:
            rows.extend(provider.inventory())
            portfolio = getattr(provider, "portfolio_inventory", None)
            if callable(portfolio):
                rows.extend(portfolio())
        result: list[dict] = []
        for item in rows:
            row = dict(item)
            bound = self._bindings.get(row["capability_id"])
            selected = (
                bound is not None
                and row.get("provider_id") == bound.provider_id
            )
            row["selected_for_execution"] = selected
            if not selected and row.get("executable") is True:
                row["executable"] = False
                row["reason"] = "provider_not_selected_for_execution"
            result.append(row)
        return sorted(result, key=lambda item: (
            item["capability_id"], item.get("provider_id") or "",
        ))
