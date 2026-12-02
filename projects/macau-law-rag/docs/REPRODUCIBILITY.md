# Reproducibility

## Aggregate analysis

Use Python 3.11 or later in a virtual environment. From the root of your cloned `data-science-project` repository, enter the Macau-law project folder before running its commands:

```powershell
Set-Location projects/macau-law-rag
python -m pip install -r requirements.txt
python -m analysis.portfolio_metrics --summary data/portfolio_summary.json --output-dir assets/visualizations
python -m pytest -q
python -m ruff check src scripts analysis tests
```

The analysis command uses the checked-in, sanitized aggregate summary and writes `01-retrieval-eligibility.png` and `02-version-evidence-counts.png` under `assets/visualizations/`. Chart generation requires no legal-text download, API key or semantic model. The summary records corpus version `sha256-d108e2d42e314aed` and manifest date 2026-11-22.

## Refresh from a local manifest

The official source URLs and registered scope can be inspected in [law_rag_registry.json](../data/sources/law_rag_registry.json). In the full application environment, `更新法律資料.cmd` (Update Legal Data) refreshes the registered sources and writes a new local manifest. It can download full legal texts, so check the official reuse terms before keeping or sharing those downloads.

If you already have a local manifest available and permission to use its metadata, stay in the Macau-law project folder and pass its path explicitly:

```powershell
python -m analysis.portfolio_metrics --manifest <path-to-local-manifest.json> --summary data/portfolio_summary.json --output-dir assets/visualizations
```

The command exports only aggregate fields. Review the new output and confirm it contains no local paths before committing it. Do not add the source manifest, corpus, raw snapshots or version package to this repository without reviewing permissions and privacy.

The refresh workflow was not re-run from a fresh public clone for this course candidate. The checked-in counts were derived from the dated manifest already present in the project workspace. The analysis and chart commands above were run against the candidate's aggregate summary.

## Local RAG application

The RAG application's setup also requires its corpus, raw sources and, for semantic retrieval, locally prepared models. These inputs are not included in this public course candidate. The course analysis can be reproduced without downloading or querying legal text.

## Dependency record

`requirements.txt` installs the project runtime, the local Streamlit demo, test/lint tools and Matplotlib. Exact optional packages are specified in `pyproject.toml`. Semantic model dependencies are not installed by this course analysis setup.

The portfolio page lives in the separate [Data Science Portfolio repository](https://github.com/TAN-MIN-FAI-MICKY/data-science-portfolio). This project folder does not contain a second static website.
