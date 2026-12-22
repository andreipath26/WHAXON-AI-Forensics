# Engine V2 Batch 10 / P8 — remediation validation and admission evidence

This batch extends the P8 foundation with three offline, fail-closed contracts:

- proposal validation against an operator-supplied snapshot;
- provider admission review separated from capability registration and runtime
  authorization;
- immutable remediation audit lineage across proposal, validation, approval,
  application outcome, verification, and rollback states.

None of these contracts writes a working tree, invokes a shell, opens a socket,
installs a provider, activates a capability, or grants execution permission.

The dedicated `batch10-p8-remediation-admission-audit` CI job runs the focused
tests, Ruff, compilation, and whitespace checks and is required by the full
merge gate.

This batch still does not claim live patch application, production provider
qualification, UI completion, or enterprise integration. Those require separate
adapters and exact-candidate evidence.
