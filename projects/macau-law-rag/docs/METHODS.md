# Methods

## Research question

Among the registered Macau-law snapshots, how many are eligible for article retrieval, and how many article-version records and chains are present?

## Analysis unit

The unit for the first chart is a source snapshot counted by the project's manifest. A snapshot is classified as retrieval-eligible or metadata-only by the project metadata. The second chart counts version records and article chains from the linked version-package metadata.

## Procedure

1. Read the manifest's corpus version, generation date, document counts and article-version counts.
2. Select only aggregate fields for the public summary.
3. Check that retrieval-eligible plus metadata-only documents equal the registered snapshot total.
4. Check that version-record count is at least the chain count.
5. Render two bar charts from the validated summary.

The procedure is implemented in `analysis/portfolio_metrics.py`. The tests use a synthetic manifest fixture and confirm both count validation and chart generation.

## Results

For corpus `sha256-d108e2d42e314aed`, the manifest generated on 2026-11-22 lists 792 snapshots: 681 retrieval-eligible and 111 metadata-only. It records 200 article-version records across 186 chains.

## Interpretation

The retrieval-eligible share is 681/792 of this manifest's snapshots. The metadata-only share is 111/792. These proportions describe the registered snapshots only. They must not be reported as the percentage of Macau's legal system covered.

The difference between 200 records and 186 chains describes the structure of stored version evidence. It does not show that every article or amendment is represented.

## Reproduction

Install dependencies, regenerate charts from the checked-in summary, and run the tests as shown in the [repository README](../README.md#methods).
