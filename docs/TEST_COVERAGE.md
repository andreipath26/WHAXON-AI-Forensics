# Test coverage

WHAXON measures Python coverage for `whaxon.core` with branch coverage enabled.
The shared configuration lives in `pyproject.toml`, so local runs, CI, and
release qualification use the same source scope and reporting defaults.

Run the suite with the standard local command:

```bash
python -m pytest tests/ --cov --cov-report=term-missing \
  --cov-report=xml:coverage.xml --cov-report=json:coverage.json
```

The terminal report is useful for review; the XML and JSON reports are machine-
readable evidence. CI uploads its reports as artifacts. Coverage is currently
an audit signal rather than a single global pass/fail threshold: use the
missing-line report to add focused tests for core behavior, especially
fail-closed and recovery paths, without allowing large untouched modules to
hide regressions in already exercised code.
