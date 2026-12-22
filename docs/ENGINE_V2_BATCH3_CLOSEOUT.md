# Engine V2 Batch 3 closeout

## Scope

Batch 3 closes the AI and session execution boundary without expanding
authorization or creating a second scheduler:

1. AI requests have a proposal-only compatibility bridge into the V2 plan
   compiler; the legacy AI execution endpoint remains retired unless the
   explicit `proposal_only: true` flag is supplied.
2. Metasploit, SSH, SMB and WMI session dispatch requires a scheduler-owned
   `WorkflowTask`, a matching typed capability, and active plan/attempt
   identity before any transport effect.
3. AI/session callsites, provider ordering, closed-session behavior and model
   broker boundaries have exact regression inventory and dedicated CI
   qualification.

## Acceptance evidence

The dedicated `batch3-ai-session-no-bypass` CI job runs the exact Batch 3
inventory and no-bypass tests and is a required input to `full-merge-gate`.
The local candidate qualification also passed 266 focused tests covering the
Batch 3 tests plus the affected AI, workflow, session, Metasploit and runner
regressions. Ruff, Python compilation, CI YAML parsing and `git diff --check`
passed on the same candidate.

## Boundaries

Batch 3 does not claim externally-qualified Metasploit/SMB/SSH/WMI operation,
full autonomous execution, port-forward capability admission, or release
qualification. Those remain separate roadmap work and are still fail-closed.
