# Engine V2 Batch 8 P7 — Seeded measurement lab

This slice adds a reproducible local benchmark harness for measuring a small,
synthetic fixture corpus. It is deliberately not a scanner, does not contact
real targets, and does not use vendor performance claims.

## Run

```bash
python scripts/benchmark_batch8_p7_seeded_lab.py \
  --candidate-sha "$(git rev-parse HEAD)" \
  --report artifacts/batch8-p7/report.json
```

The report is self-contained JSON and should be retained as a CI artifact. The
declared seed is `20261222`; accepting a different seed is rejected so that a
measurement cannot silently change its corpus. Runtime-dependent fields are
reported separately from deterministic fixture and scoring fields.

## Report contract

Each report includes:

- synthetic ground truth and per-case predicted findings;
- true positives, false positives, false negatives, precision, recall, F1, and
  coverage, including per-category counts;
- evidence-field completeness scores for every predicted finding;
- wall-clock and CPU timing, peak resident memory, and an explicit zero local
  cost with its basis;
- candidate SHA, harness version, fixture digest, Python/platform information,
  and Wilson 95% intervals with a finite-corpus caveat;
- retention flags proving the JSON is self-contained and that real targets and
  vendor claims were not used.

The baseline detector is intentionally transparent and includes a known false
positive and a known miss. These are measurement fixtures, not a quality claim
about WHAXON or any other detector. A future local detector can be integrated
behind the same report contract without changing the seeded corpus or scoring.

## Limitations

The corpus is finite and synthetic. Coverage is corpus coverage, not source-code
coverage and not real-world detection coverage. Confidence intervals are
descriptive only. Resource values are local process measurements and cost is
zero because the harness performs no network, model, or vendor service calls.
