# Engine V2 Batch 9 / P8 — Metasploit/Armitage contract

This slice adds `whaxon.core.metasploit_contract`, a bounded normalization
contract for the read-only capability surfaces commonly exposed by
Metasploit/Armitage: modules, module options, payloads, jobs, sessions, routes,
and pivots.

## Contract

`normalize_inventory(raw, limit=200)` accepts already-produced mappings or
lists and returns a deterministic envelope with `schema_version`, provider
identity, per-entity rows, and counts. Each row has an envelope `id`, a
normalized singular `kind`, and bounded `data`. Each entity is capped at the
requested limit (1–2,000); values are depth/field/text bounded and keys that
look like passwords, tokens, cookies, credentials, or private keys are
redacted. Missing or malformed collections normalize to empty collections.

`capability_inventory()` exposes one capability row per surface. Readiness is
an inventory claim (`registered`, `installed`, `smoke_tested`, `lab_validated`,
`end_to_end_verified`, `blocked`, or `unknown`) with a required basis. It is
independent from `authorization_granted`, which defaults to `false` and has its
own basis. `authorization_required` is always true for these surfaces.

`build_contract()` combines both views. The contract is inventory-only: it
does not connect to RPC, invoke modules, create jobs or sessions, configure
routes, or authorize dispatch. A readiness value, including
`end_to_end_verified`, never grants authorization by itself.

## Qualification

`tests/test_batch9_p8_metasploit_contract.py` uses synthetic dictionaries only.
It verifies all seven surfaces, result bounds, secret redaction, input
immutability, stable identity, malformed-input handling, and readiness /
authorization separation. It does not contact a Metasploit RPC endpoint or
claim that a Framework installation is present or operational.
