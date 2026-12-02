# Dataset Card

## Identity

- **Project:** Macau Law Gazette RAG
- **Dataset represented:** the aggregate metadata of the local published corpus manifest and its linked article-version package
- **Corpus version:** `sha256-d108e2d42e314aed`
- **Manifest generated:** 2026-11-22
- **Portfolio checked:** 2026-12-02

## Source and contents

The [project source registry](../data/sources/law_rag_registry.json) lists official government legal and gazette URLs. The checked-in summary contains only these aggregate fields:

| Measure | Value | Unit |
|---|---:|---|
| Registered source snapshots | 792 | snapshots |
| Retrieval-eligible documents | 681 | documents |
| Metadata-only documents | 111 | documents |
| Article-version records | 200 | records |
| Article-version chains | 186 | chains |

The public repository includes the source URL registry and the aggregate summary. It does not include raw downloads or full legal texts.

## Collection and processing

The project updater collects currently registered official sources. The summary script reads a local `manifest.json`, selects the documented counts and corpus version, verifies count relationships, and writes `data/portfolio_summary.json`. Chart generation uses this summary.

## Intended use

This summary supports a descriptive course analysis of snapshot retrieval eligibility and the quantity of stored article-version evidence. It is not a law index, legal-status opinion, legal advice, or an evaluation of answer accuracy.

## Permission and privacy

The manifest identifies official source URLs, but redistribution permission for the full text of all sources has not been verified. Full texts and raw snapshots are not included. The aggregate summary contains no user questions, answers, account data, or personal information.

## Known gaps

Counts depend on the dated manifest. The corpus is partial. Retrieval eligibility does not establish legal completeness, correctness, or current legal effect. The version package covers only a subset of laws and histories.
