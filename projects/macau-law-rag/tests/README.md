# Test Scope

Run the public, self-contained checks from the repository root:

```powershell
python -m pytest -q
python -m ruff check src scripts analysis tests
```

The included application tests use synthetic fixtures and the checked-in
source registry. Portfolio tests validate aggregate-count consistency and
both chart outputs.

Tests that require the full local corpus, raw law snapshots, prepared semantic
indexes or private dialogue-evaluation evidence are not included in this
public course repository. The original working project has additional
environment-dependent tests. Its recorded 624-test result is dated
2026-11-24 and is not a result for this clean public checkout.
