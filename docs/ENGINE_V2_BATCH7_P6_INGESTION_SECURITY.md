# Engine V2 Batch 7 — P6 Bounty Ingestion Security

**Scope:** public/pasted bug-bounty program ingestion. **Status:** implemented
as a bounded security slice; no external target is contacted by the regression
suite.

## Security boundary

The importer remains a draft-only, heuristic parser. It never saves a policy,
activates a programme, launches a test, or submits a report. All fetched URLs
must be HTTPS YesWeHack programme URLs, use standard port 443, resolve only to
globally routable addresses, and remain within the allowlisted host set at each
redirect. Connections are pinned to the validated address and have both an
I/O timeout and a 20-second total redirect-chain budget.

Responses are restricted to identity-encoded HTML/plain text and 2 MiB. The
web endpoint rejects an oversized JSON envelope before parsing it. Imported
source is explicitly marked untrusted and heuristic-only; instruction-shaped
text is reported as a warning and is never treated as an instruction.

## Provenance and redaction

Drafts retain a SHA-256 digest, retrieval time, content type, parser/version,
byte count, and trust/interpretation markers. Evidence excerpts and extracted
fields are redacted before leaving the importer. Authorization/Bearer values,
JWTs, token-like fields, and URL query values are not returned in the draft or
evidence response.

## Regression qualification

The ingestion-specific tests cover:

- HTTPS/host/path validation and rejection of private or mixed DNS answers;
- redirect revalidation before a follow-up request;
- bounded pasted input and bounded HTTP request envelopes;
- credential/query redaction and prompt-injection warning behavior;
- HTML script/style exclusion and provenance/HITL invariants.

Run locally with:

```bash
python -m pytest -q tests/test_bounty_ingest.py tests/test_bounty_parse.py tests/test_web_bounty_ingest.py
```

The CI job `batch7-p6-ingestion-security` runs these tests plus the bounty
policy/report redaction regressions. It is included in `full-merge-gate`.
