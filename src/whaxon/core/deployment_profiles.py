"""External database (A233, A253) and reverse-proxy deployment profiles (A250)."""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit


class DeploymentProfileError(ValueError):
    """Raised when a database or reverse-proxy profile violates security constraints."""


@dataclass(frozen=True)
class DatabaseProfile:
    backend: str  # "sqlite" | "postgresql"
    dsn: str
    ssl_mode: str = "verify-full"
    pool_size: int = 10
    max_overflow: int = 5

    def __post_init__(self) -> None:
        b = self.backend.strip().lower()
        if b not in {"sqlite", "postgresql"}:
            raise DeploymentProfileError(f"unsupported database backend: {self.backend!r}")
        if b == "postgresql":
            parsed = urlsplit(self.dsn)
            if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
                raise DeploymentProfileError("postgresql DSN must use postgresql:// scheme with host")
            if self.ssl_mode not in {"require", "verify-ca", "verify-full"}:
                raise DeploymentProfileError(
                    "postgresql profile requires ssl_mode in {require, verify-ca, verify-full}"
                )
        if self.pool_size < 1 or self.max_overflow < 0:
            raise DeploymentProfileError("invalid database pool sizing")


@dataclass(frozen=True)
class ReverseProxyProfile:
    proxy_type: str  # "nginx" | "caddy" | "traefik"
    trusted_cidrs: tuple[str, ...]
    require_tls: bool = True
    hsts_max_age: int = 31536000
    trust_x_forwarded_for: bool = True

    def __post_init__(self) -> None:
        if self.proxy_type.strip().lower() not in {"nginx", "caddy", "traefik"}:
            raise DeploymentProfileError(f"unsupported proxy_type: {self.proxy_type!r}")
        if not self.trusted_cidrs:
            raise DeploymentProfileError("trusted_cidrs must not be empty")
        for cidr in self.trusted_cidrs:
            try:
                ipaddress.ip_network(cidr, strict=False)
            except ValueError as exc:
                raise DeploymentProfileError(f"invalid trusted CIDR: {cidr!r}") from exc
        if not self.require_tls:
            raise DeploymentProfileError("reverse-proxy profile must require TLS termination")
        if self.hsts_max_age < 0:
            raise DeploymentProfileError("hsts_max_age must be non-negative")
