from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt


def _count(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def validate_summary(summary: Mapping[str, Any]) -> None:
    required = (
        "schema_version",
        "corpus_version",
        "manifest_generated_at",
        "source_snapshot_count",
        "retrieval_eligible_document_count",
        "metadata_only_document_count",
        "article_version_record_count",
        "article_chain_count",
    )
    missing = [field for field in required if field not in summary]
    if missing:
        raise ValueError(f"summary is missing required fields: {', '.join(missing)}")

    if type(summary["schema_version"]) is not int or summary["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    for field in ("corpus_version", "manifest_generated_at"):
        if not isinstance(summary[field], str) or not summary[field].strip():
            raise ValueError(f"{field} must be a non-empty string")

    counts = {
        field: _count(summary[field], field)
        for field in required[3:]
    }
    if (
        counts["retrieval_eligible_document_count"]
        + counts["metadata_only_document_count"]
        != counts["source_snapshot_count"]
    ):
        raise ValueError(
            "retrieval and metadata-only counts must sum to document_count"
        )
    if counts["article_version_record_count"] < counts["article_chain_count"]:
        raise ValueError(
            "version records must be greater than or equal to version chains"
        )


def summary_from_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    versions = manifest.get("article_versions")
    if not isinstance(versions, Mapping):
        raise TypeError("manifest article_versions must be an object")

    source_count = _count(manifest.get("source_count"), "source_count")
    document_count = _count(manifest.get("document_count"), "document_count")
    if source_count != document_count:
        raise ValueError("source_count must match document_count")

    summary = {
        "schema_version": 1,
        "corpus_version": manifest.get("corpus_version"),
        "manifest_generated_at": manifest.get("generated_at"),
        "source_snapshot_count": document_count,
        "retrieval_eligible_document_count": manifest.get(
            "retrieval_eligible_document_count"
        ),
        "metadata_only_document_count": manifest.get("metadata_only_document_count"),
        "article_version_record_count": versions.get("version_count"),
        "article_chain_count": versions.get("article_chain_count"),
    }
    validate_summary(summary)
    return summary


def load_summary(path: Path) -> dict[str, Any]:
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON summary: {path}") from exc

    if not isinstance(summary, dict):
        raise TypeError("summary must be a JSON object")
    validate_summary(summary)
    return summary


def _annotate_bars(axis: Any, bars: Any) -> None:
    axis.bar_label(bars, padding=4, fmt="%d", fontsize=15)
    axis.tick_params(axis="both", labelsize=14)
    axis.xaxis.label.set_size(15)
    axis.yaxis.label.set_size(15)
    axis.title.set_size(19)


def render_charts(summary: Mapping[str, Any], output_dir: Path) -> list[Path]:
    validate_summary(summary)
    output_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = output_dir / "01-retrieval-eligibility.png"
    figure, axis = plt.subplots(figsize=(7.4, 4.6), layout="constrained")
    bars = axis.bar(
        ["Retrieval-eligible", "Metadata-only"],
        [
            summary["retrieval_eligible_document_count"],
            summary["metadata_only_document_count"],
        ],
        color=["#167D8D", "#E5A044"],
        width=0.58,
    )
    axis.set_title("Retrieval Eligibility of Registered Snapshots")
    axis.set_xlabel("Snapshot status")
    axis.set_ylabel("Documents")
    axis.set_ylim(
        0,
        max(summary["source_snapshot_count"] * 1.12, 1),
    )
    axis.grid(axis="y", alpha=0.22)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    _annotate_bars(axis, bars)
    figure.savefig(snapshot_path, dpi=180, facecolor="white")
    plt.close(figure)

    versions_path = output_dir / "02-version-evidence-counts.png"
    figure, axis = plt.subplots(figsize=(7.4, 4.6), layout="constrained")
    bars = axis.bar(
        ["Version records", "Article chains"],
        [
            summary["article_version_record_count"],
            summary["article_chain_count"],
        ],
        color=["#39856B", "#D96B57"],
        width=0.58,
    )
    axis.set_title("Article-Version Evidence in the Corpus")
    axis.set_xlabel("Evidence type")
    axis.set_ylabel("Count (records / chains)")
    axis.set_ylim(
        0,
        max(summary["article_version_record_count"] * 1.12, 1),
    )
    axis.grid(axis="y", alpha=0.22)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    _annotate_bars(axis, bars)
    figure.savefig(versions_path, dpi=180, facecolor="white")
    plt.close(figure)

    return [snapshot_path, versions_path]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a safe aggregate summary and two portfolio charts."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Optional local manifest used to refresh the aggregate summary.",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=Path("data/portfolio_summary.json"),
        help="Aggregate JSON input or output path.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("assets/visualizations"),
        help="Directory for generated PNG charts.",
    )
    args = parser.parse_args(argv)

    if args.manifest:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            parser.error("manifest must be a JSON object")
        summary = summary_from_manifest(manifest)
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    else:
        summary = load_summary(args.summary)

    paths = render_charts(summary, args.output_dir)
    for path in paths:
        print(path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
