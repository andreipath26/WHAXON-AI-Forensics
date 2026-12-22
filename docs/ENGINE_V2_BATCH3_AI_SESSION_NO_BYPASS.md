# Batch 3 Slice C — AI/session no-bypass acceptance

**Status:** acceptance definition and CI guard; this document does not claim
that the broader AI/session migration or release gates are complete.

## Source reconciliation

The roadmap places legacy caller migration and no-bypass evidence under P2,
with lifecycle evidence tracked by G05. Batch 2 closed the historical requeue
slice and retired the legacy worker/follow-up execution authorities. The next
bounded acceptance slice is the remaining AI/session execution boundary:

- `src/whaxon/ai/executor.py` — injected AI action callbacks;
- `src/whaxon/core/ai_bridge.py` — explicit legacy compatibility bridge;
- `src/whaxon/core/session_v2.py` — bounded MSF, SMB, SSH and WMI session
  providers;
- AI provider backends — brokered model traffic, not target execution.

The existing broad callsite census remains authoritative for the whole tree.
This slice adds a narrow, exact inventory and behavioral guard for the AI and
session seams only.

## Concrete closeout criteria

Batch 3 Slice C closes only when all criteria below are true on the same exact
candidate commit:

1. **Exact callsite inventory:** the AI/session inventory test reports exactly
   the seven currently classified effect callsites. Any added or removed call
   must be classified before the expected map changes.
2. **AI execution gates:** the executor rejects unknown tools, free-form
   arguments, out-of-scope targets, target-lock mismatches, duplicate actions,
   missing sessions and closed sessions before invoking an injected effect
   callback. The closed-session regression must pass.
3. **Legacy bridge fail-closed behavior:** the retained `ai_bridge` runner
   bridge explicitly passes `allow_out_of_scope=False`; legacy AI CLI/API
   retirement tests continue to prove default denial and no state access.
4. **Session provider ordering:** every `session_v2.py` dispatch method calls
   task/provider resolution and execution-scope evaluation before its first
   session/process effect. The static ordering test must pass.
5. **Broker boundary:** AI model backends contain no direct
   `urllib.request.urlopen` calls; provider traffic uses the existing broker
   authorization boundary.
6. **Required CI evidence:** the dedicated
   `batch3-ai-session-no-bypass` job passes and is included in
   `full-merge-gate` on full, non-draft CI.

## Explicit non-claims

This slice does not claim that all legacy AI/session clients have been
migrated, that Metasploit/SMB/SSH/WMI providers are externally qualified, or
that G05/G10 release acceptance is closed. It adds regression protection and a
reviewable acceptance boundary without changing core execution behavior.
