"""Read-only, bounded Metasploit Framework module discovery over RPC.

This module only calls inventory/introspection RPC methods. It never dispatches
modules, opens consoles, or creates jobs, handlers, sessions, or routes.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit, urlunsplit

MODULE_FAMILIES = (
    "auxiliary", "exploit", "post", "payload", "encoder", "nop", "evasion",
)
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$")
_MAX_RESULTS = 2000
_MAX_SEARCH = 200
_MAX_FIELDS = 256
_MAX_TEXT = 4096
_INFO_FIELDS = frozenset({
    "name", "fullname", "description", "rank", "authors", "references",
    "platform", "arch", "targets", "default_target", "options", "notes",
    "disclosure_date", "privileged", "stance", "check", "license", "file",
})


class ReadOnlyRpc(Protocol):
    def call(self, method: str, arguments: list[Any]) -> Any: ...


@dataclass(frozen=True)
class FrameworkIdentity:
    instance_id: str
    endpoint: str
    version: dict[str, Any]
    edition: str
    supported_families: tuple[str, ...]
    rpc_capabilities: tuple[str, ...]


def _bounded_text(value: Any, *, limit: int = _MAX_TEXT) -> str:
    text = str(value)
    return text[:limit]


def _clean(value: Any, *, depth: int = 0) -> Any:
    """Bound and normalize RPC metadata before returning it to API/UI callers."""
    if depth > 5:
        return "[depth-limited]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _bounded_text(value)
    if isinstance(value, (list, tuple)):
        return [_clean(item, depth=depth + 1) for item in value[:_MAX_FIELDS]]
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in list(value.items())[:_MAX_FIELDS]:
            if isinstance(key, (str, int)):
                safe_key = _bounded_text(key, limit=128)
                if re.search(r"(?:pass(?:word)?|secret|token|credential|cookie|authorization|api[_-]?key|private[_-]?key)", safe_key, re.I):
                    if isinstance(item, dict):
                        option = _clean(item, depth=depth + 1)
                        if isinstance(option, dict):
                            for secret_field in ("default", "value", "current_value"):
                                if secret_field in option:
                                    option[secret_field] = "[redacted]"
                            cleaned[safe_key] = option
                        else:
                            cleaned[safe_key] = "[redacted]"
                    else:
                        cleaned[safe_key] = "[redacted]"
                else:
                    cleaned[safe_key] = _clean(item, depth=depth + 1)
        return cleaned
    return _bounded_text(value)


def _valid_module_name(name: Any) -> bool:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        return False
    return all(component not in {"", ".", ".."} for component in name.split("/"))


def _module_names(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value[:_MAX_RESULTS]:
        name = item.get("fullname") if isinstance(item, dict) else item
        if isinstance(name, str) and _valid_module_name(name):
            result.append(name)
    return sorted(set(result))


class MetasploitReadOnlyInventory:
    """Read-only inventory facade for one connected Framework RPC client."""

    def __init__(self, rpc: ReadOnlyRpc, *, endpoint: str, max_results: int = _MAX_RESULTS):
        if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 512:
            raise ValueError("Metasploit endpoint identity is invalid")
        if type(max_results) is not int or not 1 <= max_results <= _MAX_RESULTS:
            raise ValueError("max_results must be between 1 and 2000")
        parsed = urlsplit(endpoint)
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Metasploit endpoint must not contain credentials")
        # Strip query/fragment, which may contain bearer tokens or other secrets.
        self._rpc = rpc
        self.endpoint = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", "")) if parsed.scheme else endpoint
        self.max_results = max_results

    def _call(self, method: str, args: list[Any] | None = None) -> Any:
        # Explicit allowlist prevents this facade from becoming an arbitrary RPC path.
        if method not in {
            "core.version", "module.auxiliary", "module.exploits", "module.post",
            "module.payloads", "module.encoders", "module.nops", "module.evasion",
            "module.search", "module.info", "module.options", "module.targets",
            "module.compatible_payloads", "module.target_compatible_payloads",
        }:
            raise ValueError("RPC method is not in the read-only inventory allowlist")
        return self._rpc.call(method, args or [])

    def identity(self) -> FrameworkIdentity:
        raw = self._call("core.version")
        if not isinstance(raw, dict):
            raise RuntimeError("Metasploit core.version returned an invalid response")
        version = _clean(raw)
        version_text = str(raw.get("version", "unknown"))
        # Framework Community/Pro edition cannot be inferred from version alone.
        edition_value = raw.get("edition")
        edition = edition_value if isinstance(edition_value, str) and edition_value.casefold() in {
            "framework", "community", "pro",
        } else "unknown"
        supported = []
        methods = ["core.version"]
        for family in MODULE_FAMILIES:
            method = "module." + {
                "exploit": "exploits", "payload": "payloads", "encoder": "encoders", "nop": "nops",
            }.get(family, family) if family != "evasion" else "module.evasion"
            try:
                self._call(method)
            except Exception:
                continue
            supported.append(family)
            methods.append(method)
        instance_id = hashlib.sha256(
            (self.endpoint + "\0" + version_text).encode("utf-8")
        ).hexdigest()[:24]
        return FrameworkIdentity(
            instance_id=instance_id,
            endpoint=self.endpoint,
            version=version if isinstance(version, dict) else {},
            edition=edition,
            supported_families=tuple(supported),
            rpc_capabilities=tuple(sorted(set(methods))),
        )

    def list_modules(self, family: str, *, limit: int = 200) -> list[str]:
        if family not in MODULE_FAMILIES:
            raise ValueError("unsupported Metasploit module family")
        if type(limit) is not int or not 1 <= limit <= self.max_results:
            raise ValueError("limit is outside the configured result bound")
        method = "module." + {
            "payload": "payloads", "encoder": "encoders", "nop": "nops",
        }.get(family, family)
        return _module_names(self._call(method))[:limit]

    def search(self, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            raise ValueError("search query must contain 1 to 256 characters")
        if type(limit) is not int or not 1 <= limit <= _MAX_SEARCH:
            raise ValueError("search limit must be between 1 and 200")
        raw = self._call("module.search", [query.strip()])
        if not isinstance(raw, list):
            raise RuntimeError("Metasploit module.search returned an invalid response")
        results = []
        for item in raw[:min(limit, self.max_results)]:
            if isinstance(item, dict):
                cleaned = _clean(item)
                if isinstance(cleaned, dict):
                    results.append(cleaned)
            elif isinstance(item, str) and _NAME_RE.fullmatch(item):
                results.append({"fullname": item})
        return results

    def module_metadata(self, family: str, name: str) -> dict[str, Any]:
        if family not in MODULE_FAMILIES or not _valid_module_name(name):
            raise ValueError("invalid Metasploit module identity")
        # These RPC calls only inspect metadata; module.use wrappers are avoided.
        info = self._call("module.info", [family, name])
        options = self._call("module.options", [family, name])
        if not isinstance(info, dict) or not isinstance(options, dict):
            raise RuntimeError("Metasploit returned invalid module metadata")
        metadata = {key: _clean(value) for key, value in info.items() if key in _INFO_FIELDS}
        metadata["options"] = _clean(options)
        metadata["family"] = family
        metadata["fullname"] = f"{family}/{name}"
        metadata["targets"] = _clean(self._optional("module.targets", [family, name]))
        metadata["compatible_payloads"] = _clean(
            self._optional("module.compatible_payloads", [family, name])
        )
        metadata["target_compatible_payloads"] = _clean(
            self._optional("module.target_compatible_payloads", [family, name])
        )
        return metadata

    def _optional(self, method: str, args: list[Any]) -> Any:
        try:
            return self._call(method, args)
        except Exception:
            return None

    def snapshot(self, *, families: tuple[str, ...] = MODULE_FAMILIES,
                 limit_per_family: int = 200) -> dict[str, Any]:
        """Return a bounded inventory snapshot with explicit per-family errors."""
        identity = self.identity()
        modules = {}
        errors = {}
        for family in families:
            if family not in MODULE_FAMILIES:
                raise ValueError("unsupported Metasploit module family")
            try:
                modules[family] = self.list_modules(family, limit=limit_per_family)
            except Exception as exc:
                modules[family] = []
                errors[family] = type(exc).__name__
        return {
            "identity": {
                "instance_id": identity.instance_id,
                "endpoint": identity.endpoint,
                "version": identity.version,
                "edition": identity.edition,
                "supported_families": list(identity.supported_families),
                "rpc_capabilities": list(identity.rpc_capabilities),
            },
            "modules": modules,
            "errors": errors,
        }
