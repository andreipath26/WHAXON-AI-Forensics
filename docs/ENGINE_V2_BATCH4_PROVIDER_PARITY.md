# Engine V2 Batch 4 — provider parity closeout boundary

## Scope

Batch 4 covers the implementation-side parity boundary for the roadmap's
Nemesis, Hydra and Impacket provider gaps, plus the WMI negotiated-port
contract that those providers depend on:

- upstream modes, fields and truthful unsupported behavior for Nemesis;
- Hydra service/module options, pinned credential sources, redaction and
  bounded proxy-url enumeration behavior;
- typed Impacket/SMB/WMI capability coverage and default-deny legacy hooks;
- explicit, bounded WMI DCOM/RPC port ranges carried into the network policy.

Provider implementation parity is distinct from target-host qualification.
This batch must not claim that a host firewall, BPF attachment, remote proxy,
Nemesis L2/L3 path or WMI negotiated-port enforcement has been qualified on a
production target.

## Acceptance

The dedicated `batch4-provider-parity` CI job runs the provider parity,
network-policy, provider-inventory and legacy-adapter regression suites on the
same candidate commit. The job is required by `full-merge-gate`.

Batch 4 closes only after the implementation tests and the focused provider
qualification pass. Any provider behavior that cannot be safely represented by
the typed contract remains explicitly blocked or unqualified rather than being
silently exposed through a legacy adapter.
