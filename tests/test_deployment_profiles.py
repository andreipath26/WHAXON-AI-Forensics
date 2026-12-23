"""Tests for external database and reverse-proxy deployment profiles (A233, A250, A253)."""
from __future__ import annotations

import pytest

from whaxon.core.deployment_profiles import (
    DatabaseProfile,
    DeploymentProfileError,
    ReverseProxyProfile,
)


def test_database_profile_enforces_postgresql_ssl() -> None:
    ok = DatabaseProfile(
        backend="postgresql",
        dsn="postgresql://whaxon@db.internal:5432/whaxon",
        ssl_mode="verify-full",
    )
    assert ok.backend == "postgresql"

    with pytest.raises(DeploymentProfileError, match="ssl_mode"):
        DatabaseProfile(
            backend="postgresql",
            dsn="postgresql://whaxon@db.internal:5432/whaxon",
            ssl_mode="disable",
        )


def test_reverse_proxy_profile_validates_cidrs_and_tls() -> None:
    proxy = ReverseProxyProfile(
        proxy_type="nginx",
        trusted_cidrs=("10.0.0.0/8", "127.0.0.1/32"),
    )
    assert proxy.require_tls is True

    with pytest.raises(DeploymentProfileError, match="invalid trusted CIDR"):
        ReverseProxyProfile(proxy_type="caddy", trusted_cidrs=("not-a-cidr",))
    with pytest.raises(DeploymentProfileError, match="TLS termination"):
        ReverseProxyProfile(proxy_type="nginx", trusted_cidrs=("10.0.0.0/8",), require_tls=False)
