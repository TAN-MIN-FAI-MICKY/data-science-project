from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

from analysis.portfolio_metrics import (
    load_summary,
    render_charts,
    summary_from_manifest,
    validate_summary,
)


@pytest.fixture
def manifest() -> dict:
    return {
        "corpus_version": "sha256-example",
        "generated_at": "2026-11-22T11:13:18+00:00",
        "document_count": 792,
        "source_count": 792,
        "retrieval_eligible_document_count": 681,
        "metadata_only_document_count": 111,
        "article_versions": {
            "version_count": 200,
            "article_chain_count": 186,
        },
        "raw_snapshot_dir": "C:/private/workstation/data/raw",
        "source_manifest": "C:/private/workstation/data/raw/source_manifest.json",
    }


def test_summary_exports_only_aggregate_counts(manifest: dict) -> None:
    summary = summary_from_manifest(manifest)

    assert summary["source_snapshot_count"] == 792
    assert summary["retrieval_eligible_document_count"] == 681
    assert summary["metadata_only_document_count"] == 111
    assert summary["article_version_record_count"] == 200
    assert summary["article_chain_count"] == 186
    assert "source_manifest" not in summary
    assert "raw_snapshot_dir" not in summary


def test_checked_in_summary_is_sanitized_and_matches_recorded_counts() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    summary = load_summary(repository_root / "data/portfolio_summary.json")

    assert summary["source_snapshot_count"] == 792
    assert summary["retrieval_eligible_document_count"] == 681
    assert summary["metadata_only_document_count"] == 111
    assert summary["article_version_record_count"] == 200
    assert summary["article_chain_count"] == 186
    assert all("path" not in field.lower() for field in summary)


def test_summary_rejects_counts_that_do_not_add_up(manifest: dict) -> None:
    manifest["metadata_only_document_count"] = 110

    with pytest.raises(ValueError, match="sum to document_count"):
        summary_from_manifest(manifest)


def test_manifest_source_count_must_match_document_count(manifest: dict) -> None:
    manifest["source_count"] = 791

    with pytest.raises(ValueError, match="source_count must match document_count"):
        summary_from_manifest(manifest)


def test_summary_validation_rejects_boolean_counts() -> None:
    summary = {
        "schema_version": 1,
        "corpus_version": "sha256-example",
        "manifest_generated_at": "2026-11-22T11:13:18+00:00",
        "source_snapshot_count": True,
        "retrieval_eligible_document_count": 1,
        "metadata_only_document_count": 0,
        "article_version_record_count": 1,
        "article_chain_count": 1,
    }

    with pytest.raises(ValueError, match="non-negative integer"):
        validate_summary(summary)


def test_summary_loader_rejects_invalid_version_relationship(
    tmp_path,
) -> None:
    summary = {
        "schema_version": 1,
        "corpus_version": "sha256-example",
        "manifest_generated_at": "2026-11-22T11:13:18+00:00",
        "source_snapshot_count": 792,
        "retrieval_eligible_document_count": 681,
        "metadata_only_document_count": 111,
        "article_version_record_count": 185,
        "article_chain_count": 186,
    }
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(json.dumps(summary), encoding="utf-8")

    with pytest.raises(ValueError, match="version records"):
        load_summary(summary_path)


def test_chart_renderer_writes_two_labeled_pngs(manifest: dict, tmp_path) -> None:
    summary = summary_from_manifest(manifest)

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        paths = render_charts(summary, tmp_path)

    assert [path.name for path in paths] == [
        "01-retrieval-eligibility.png",
        "02-version-evidence-counts.png",
    ]
    assert all(path.is_file() and path.stat().st_size > 5_000 for path in paths)
    assert all(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for path in paths)
