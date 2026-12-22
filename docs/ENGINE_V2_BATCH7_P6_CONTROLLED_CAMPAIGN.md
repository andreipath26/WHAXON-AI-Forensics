# Batch 7 P6 — Controlled Campaign Lifecycle

This slice adds a bounded, supervised campaign state machine for the existing
bug-bounty policy subsystem. It is an authorization and audit boundary, not a
scanner or request dispatcher.

## Invariants

- A campaign cannot be created unless one active program policy matches the
  exact target host.
- The envelope contains explicit permissions, expiry, maximum requests,
  concurrency, request rate, and cumulative cost.
- `autonomous=false`, `execution_enabled=false`, and
  `require_human_confirm=true` are persisted in every envelope.
- Every proposal requires explicit human confirmation and an envelope
  permission. It records `execution_submitted=false` and
  `external_action=false`; no external action is called by this module.
- Expiry is fail-closed and automatically transitions the campaign to
  `expired` when observed.
- `stop` is an emergency-stop latch. A stopped campaign cannot be resumed.
- Campaign JSON state and a hash-chained append-only JSONL audit are stored
  under `data/campaigns/` (or the configured data directory).

## State machine

`draft -> approved -> active <-> paused`

`draft|approved|active|paused -> stopped|expired`; active/paused/approved can
also transition to `completed`. Terminal states cannot be reopened.

## Interfaces

CLI:

```text
whaxon bounty campaign create --slug SLUG --target TARGET \
  --permissions observe.har --expires-at ISO8601
whaxon bounty campaign approve CAMPAIGN_ID
whaxon bounty campaign start CAMPAIGN_ID
whaxon bounty campaign propose CAMPAIGN_ID --request-id REQUEST \
  --permission observe.har --human-confirmed
whaxon bounty campaign stop CAMPAIGN_ID --reason "operator emergency"
whaxon bounty campaign audit CAMPAIGN_ID
```

HTTP routes are under `/api/bounty/campaigns`. They expose the same lifecycle,
including `/proposals`, but do not expose an execution endpoint.

Qualification is provided by `tests/test_batch7_p6_campaign.py`.
