"""Protocol & provider effect contracts for Nemesis, WMI, Hydra, and Session/Pivot."""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit


class ProviderContractError(ValueError):
    """Raised when a provider dispatch policy violates safety or scope bounds."""


@dataclass(frozen=True)
class NemesisProbePolicy:
    """Nemesis L2/L3 probe policy contract."""

    mode: str  # "tcp_syn" | "udp" | "icmp_echo" | "arp" | "ether"
    target_ip: str
    interface: str = ""
    vlan_id: int | None = None
    max_packets: int = 10

    def __post_init__(self) -> None:
        if self.mode not in {"tcp_syn", "udp", "icmp_echo", "arp", "ether"}:
            raise ProviderContractError(f"unsupported Nemesis mode: {self.mode!r}")
        try:
            ipaddress.ip_address(self.target_ip)
        except ValueError as exc:
            raise ProviderContractError(f"invalid target_ip: {self.target_ip!r}") from exc
        if self.mode in {"arp", "ether"} and not self.interface.strip():
            raise ProviderContractError(f"L2 Nemesis mode {self.mode!r} requires interface")
        if self.vlan_id is not None and not 1 <= self.vlan_id <= 4094:
            raise ProviderContractError("vlan_id must be in 1..4094")
        if not 1 <= self.max_packets <= 100:
            raise ProviderContractError("max_packets must be bounded in 1..100")


@dataclass(frozen=True)
class WMIPortRangePolicy:
    """WMI DCOM/RPC negotiated-port bounds contract."""

    endpoint_mapper_port: int = 135
    min_ephemeral_port: int = 49152
    max_ephemeral_port: int = 65535

    def __post_init__(self) -> None:
        if self.endpoint_mapper_port != 135:
            raise ProviderContractError("WMI endpoint mapper must be port 135")
        if not (1024 <= self.min_ephemeral_port <= self.max_ephemeral_port <= 65535):
            raise ProviderContractError("invalid WMI negotiated ephemeral port range")

    def allows_port(self, port: int) -> bool:
        return port == self.endpoint_mapper_port or (
            self.min_ephemeral_port <= port <= self.max_ephemeral_port
        )


@dataclass(frozen=True)
class HydraProxyPolicy:
    """Bounded Hydra module, credential-source, and HTTP proxy policy."""

    module: str
    credential_source: str  # "vault_ref" | "operator_inline"
    proxy_url: str | None = None
    max_attempts: int = 25

    def __post_init__(self) -> None:
        if self.module not in {"ssh", "http-get", "http-post-form", "smb", "rdp"}:
            raise ProviderContractError(f"unsupported Hydra module: {self.module!r}")
        if self.credential_source not in {"vault_ref", "operator_inline"}:
            raise ProviderContractError(f"invalid credential_source: {self.credential_source!r}")
        if not 1 <= self.max_attempts <= 200:
            raise ProviderContractError("Hydra max_attempts must be bounded in 1..200")
        if self.proxy_url:
            parsed = urlsplit(self.proxy_url)
            if parsed.scheme not in {"http", "https", "socks5"} or not parsed.hostname or not parsed.port:
                raise ProviderContractError("invalid Hydra proxy_url")
            if parsed.username or parsed.password:
                raise ProviderContractError("embedded proxy credentials are forbidden")


@dataclass(frozen=True)
class SessionPivotPolicy:
    """Impacket/MSF session, route, and pivot authorization contract."""

    transport: str  # "impacket_smb" | "impacket_wmi" | "msf_session"
    session_id: str
    allowed_cidrs: tuple[str, ...]
    approval_id: str

    def __post_init__(self) -> None:
        if self.transport not in {"impacket_smb", "impacket_wmi", "msf_session"}:
            raise ProviderContractError(f"unsupported session transport: {self.transport!r}")
        if not self.session_id.strip() or not self.approval_id.strip():
            raise ProviderContractError("session_id and approval_id are required")
        if not self.allowed_cidrs:
            raise ProviderContractError("allowed_cidrs must not be empty")
        for cidr in self.allowed_cidrs:
            ipaddress.ip_network(cidr, strict=False)
