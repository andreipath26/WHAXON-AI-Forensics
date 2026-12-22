# Engine V2 Batch 4 Slice B — Hydra boundary

## Audited surface

This slice covers the Hydra adapter/provider contract and the network policy
that would authorize its effects:

- the typed service/module list and module-option-to-argv mapping;
- opaque, operator-configured credential source IDs with file kind, mode,
  permissions, size and digest pinning;
- proxy destination normalization and scope checks;
- the local network boundary for proxy-server connections.

## Result

Direct Hydra service checks remain available through the typed V2 provider when
the selected service has an exact target port and its credential sources are
sealed at proposal time. Unknown service options and source-kind mismatches
fail closed.

Hydra `http-proxy` and `http-proxy-urlenum` plans may still be inspected and
scope-reviewed, but execution with `secondary_targets` is blocked. The local
nftables/BPF namespace can constrain the connection to the proxy server; it
cannot constrain requests emitted by that remote proxy. The network policy
therefore rejects non-empty `remote_effect_targets` rather than presenting
metadata as enforcement. A future receipt-capable proxy transport must use a
new explicit provider/policy contract before these effects can execute.

This is an implementation boundary, not proxy-side qualification or proof of
receipt at the secondary target.

## Regression coverage

- `tests/test_hydra_service_parity.py` verifies credential-source kind binding,
  typed HTTP-form argv rendering, upstream service coverage, and fail-closed
  proxy-effect policy validation.
- `tests/test_engine_v2_provider_proxy_isolation.py` verifies ambient proxy and
  credential environment stripping.
- `tests/test_wmi_rpc_network_policy.py` verifies that the shared policy and
  confinement machinery still preserve exact typed port behavior.
