# Macau Law Gazette RAG Portfolio

This folder is the Macau-law project in the [Data Science Project repository](https://github.com/TAN-MIN-FAI-MICKY/data-science-project). It contains a local prototype that retrieves registered Macau legal sources and returns source-grounded results, plus a reproducible analysis of aggregate corpus-manifest metadata.

The English portfolio showcase is in the [Data Science Portfolio repository](https://github.com/TAN-MIN-FAI-MICKY/data-science-portfolio). The portfolio page can link to this folder after the course changes are approved and pushed.

## Research question

Among the legal snapshots registered in the published corpus manifest, how many are eligible for article retrieval, and how many article-version records and chains are recorded?

## Findings

The manifest for corpus `sha256-d108e2d42e314aed`, generated on 2026-11-22, records 792 source snapshots. Of these, 681 are retrieval-eligible and 111 contain metadata or index information only. Its linked version package records 200 article-version records across 186 article chains.

These are counts within this project's registered corpus. They do not measure coverage of all Macau law, confirm legal effect, or establish the accuracy of generated legal answers.

![Retrieval eligibility among registered snapshots](assets/visualizations/01-retrieval-eligibility.png)

*Figure 1. Snapshot counts by retrieval eligibility. Unit: documents.*

![Article-version evidence counts](assets/visualizations/02-version-evidence-counts.png)

*Figure 2. Article-version records and chains. Units: records and chains.*

## Dataset source and permission

The [project source registry](data/sources/law_rag_registry.json) contains links to official legal and gazette pages, including the Macau government Legal Affairs Bureau. The aggregate summary is derived from the corpus manifest. The public candidate includes source URLs and aggregate counts, not the full legal-text corpus or raw snapshots.

Permission to redistribute the full text of every registered source has not been verified. This portfolio therefore does not bundle that text. Check the official source terms before redistributing legal text or source files.

## Methods

`analysis/portfolio_metrics.py` selects only the public aggregate fields from a local manifest, validates that retrieval-eligible and metadata-only counts sum to the snapshot total, and renders the two PNG charts. It does not parse legal text or compute a legal-answer accuracy score.

The charts and checked-in summary can be recreated from the public candidate:

```powershell
python -m pip install -r requirements.txt
python -m analysis.portfolio_metrics --summary data/portfolio_summary.json --output-dir assets/visualizations
python -m pytest -q
python -m ruff check src scripts analysis tests
```

To refresh the summary from a locally available manifest, run:

```powershell
python -m analysis.portfolio_metrics --manifest <path-to-local-manifest.json> --summary data/portfolio_summary.json --output-dir assets/visualizations
```

Do not commit the local manifest or corpus unless its data and redistribution permissions have been reviewed. Detailed instructions are in [Reproducibility](docs/REPRODUCIBILITY.md).

The application also contains `更新法律資料.cmd` (Update Legal Data) for refreshing registered sources in a prepared local environment. The updater may download full legal texts. Review official terms before retaining or sharing those files. The portfolio analysis needs only a manifest and does not publish downloaded text.

## Limitations and project status

- The counts describe one dated corpus manifest, not the full set of Macau laws.
- Retrieval eligibility only indicates whether the project marked a snapshot as searchable. It does not establish that the text is complete or legally effective.
- Version records and chains cover only a subset of laws and do not amount to a complete amendment history.
- The formal 60-case evaluation set remains draft, has zero human-approved cases and has not been dispatched. There is no formal answer-accuracy score.
- The application is a local demonstration prototype. Fresh-environment, desktop, cross-computer and legal-content reviews have separate acceptance requirements.

See the [Dataset Card](docs/DATASET_CARD.md), [Methods](docs/METHODS.md), [Limitations](docs/LIMITATIONS.md), [Rubric Traceability](docs/RUBRIC_TRACEABILITY.md), and [Submission Checklist](docs/SUBMISSION_CHECKLIST.md). The course Moodle pages required UM sign-in during discovery. This documentation follows the self-checklist provided by the owner and should be checked against any additional course criteria.
