from __future__ import annotations

"""Produce a release evaluation report for this project.

Refuses to run when the gold set leaks or when the gold set was approved
against a different corpus, because a report that cannot be trusted is worse
than no report at all.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from macaugov_rag.formal_eval import (
    FROZEN_GOLD_PATH,
    approved_cases,
    check_article_version_bundle,
    pilot_overlaps_frozen,
    version_files_match,
)
from macaugov_rag.manifest import corpus_sha256 as canonical_corpus_sha256
from macaugov_rag.manifest import corpus_version as manifest_corpus_version
from macaugov_rag.manifest import load_manifest
from macaugov_rag.offline import build_offline_runtime
from macaugov_rag.release_eval import (
    evaluate,
    fit_calibration,
    load_gold,
    release_gate,
    sha256_file,
)
from macaugov_rag.store import load_documents


def refuse(reason: str) -> None:
    print(json.dumps({"status": "refused", "reason": reason}, ensure_ascii=False))
    raise SystemExit(2)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Release-grade evaluation")
    parser.add_argument("--data", default="data/processed/corpus.jsonl")
    parser.add_argument("--manifest", help="Optional explicit path to the project's published manifest")
    parser.add_argument("--gold")
    parser.add_argument("--leakage")
    parser.add_argument("--output")
    parser.add_argument("--mode", choices=("release", "pilot"), default="release")
    parser.add_argument("--rerank", action="store_true", default=True)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    formal = args.mode == "release"
    output = root / (args.output or ("data/eval/release_v2.reviewed.json" if formal else "data/eval/release_report.json"))
    if output.exists():
        refuse("output_already_exists")
    data_path = (root / args.data).resolve()
    if formal and data_path != (root / "data/processed/corpus.jsonl").resolve():
        refuse("formal_evaluation_requires_published_corpus")
    if not data_path.exists():
        refuse("corpus_not_found")
    gold_path = root / (args.gold or ("data/eval/gold.v2.reviewed.jsonl" if formal else "data/eval/gold.manual.jsonl"))
    leakage_path = root / (args.leakage or ("data/eval/leakage_v2.reviewed.json" if formal
                                           else "data/eval/leakage_report.json"))
    if not gold_path.is_file():
        refuse("reviewed_gold_not_found" if formal else "gold_not_found")
    gold_sha256 = sha256_file(gold_path)
    corpus_sha256 = sha256_file(data_path)

    # The manifest is the authority for this project: it stores the short
    # "sha256-<16>" version that the service reports, not a raw file hash.
    documents = load_documents(data_path)
    manifest_path = (root / "data/processed/manifest.json").resolve()
    if args.manifest and (root / args.manifest).resolve() != manifest_path:
        refuse("evaluation must use the same published manifest as CLI and MCP")
    manifest_sha256 = sha256_file(manifest_path) if manifest_path.is_file() else None
    active_version = manifest_corpus_version(manifest_path, documents)
    frozen = root / FROZEN_GOLD_PATH
    frozen_sha256 = None
    artifact = None
    version_files = {}
    leakage_sha256 = sha256_file(leakage_path) if leakage_path.is_file() else None
    if formal:
        manifest = load_manifest(manifest_path)
        if manifest.get("corpus_sha256") != canonical_corpus_sha256(documents):
            refuse("corpus_manifest_mismatch")
        if not frozen.is_file():
            refuse("frozen_gold_not_found")
        frozen_sha256 = sha256_file(frozen)
        try:
            cases = approved_cases(gold_path, frozen, leakage_path, active_version, corpus_sha256)
            artifact, version_files = check_article_version_bundle(root, manifest)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            reason = str(exc)
            refuse(reason if re.fullmatch(r"[a-z0-9_]+", reason) else "invalid_or_missing_preflight_input")
    else:
        cases = load_gold(gold_path, active_version, mode="pilot")
        try:
            overlaps = pilot_overlaps_frozen(cases, frozen, active_version)
        except (OSError, ValueError, TypeError):
            refuse("formal_candidate_index_unreadable")
        if overlaps:
            refuse("formal_candidates_not_allowed_in_pilot")
        if leakage_sha256 is None:
            refuse("leakage report not found; run check_gold_leakage.py first")
        leakage = json.loads(leakage_path.read_text(encoding="utf-8-sig"))
        if not isinstance(leakage, dict):
            refuse("leakage report must be a JSON object")
        if (leakage.get("gold_file_sha256"), leakage.get("corpus_file_sha256")) != (gold_sha256, corpus_sha256):
            refuse("leakage report inputs do not match; rerun check_gold_leakage.py")
        if (leakage.get("strict") is not True or leakage.get("cases") != len(cases)
                or leakage.get("leakage_count") != 0 or leakage.get("rejected") != 0
                or leakage.get("accepted") != len(cases) or leakage.get("rejected_cases") != []):
            refuse("leakage report is not a complete strict pass")

    try:
        runtime = build_offline_runtime(root, data_path=data_path)
    except (OSError, ValueError) as exc:
        refuse(f"published query runtime unavailable: {exc}")
    service = runtime.service
    if service.corpus_version != active_version:
        refuse("published query runtime does not match evaluation corpus")
    version_binding = load_manifest(manifest_path).get("article_versions") or {}

    # Calibration is fitted on the same gold set only in pilot mode, where the
    # numbers are explicitly not for release. A release report must use a
    # calibration table produced by a separate, previously frozen run.
    calibration = None
    if args.mode == "pilot":
        calibration = fit_calibration([])

    if formal and not version_files_match(version_files):
        refuse("version_evidence_changed_before_evaluation")
    report = evaluate(service, cases, mode=args.mode, calibration=calibration)
    if (sha256_file(gold_path), sha256_file(data_path), sha256_file(leakage_path)) != (
        gold_sha256, corpus_sha256, leakage_sha256
    ):
        refuse("release evaluation inputs changed during evaluation")
    if (sha256_file(manifest_path) if manifest_path.is_file() else None) != manifest_sha256:
        refuse("published manifest changed during evaluation")
    if formal:
        if sha256_file(frozen) != frozen_sha256:
            refuse("frozen_set_changed_during_evaluation")
        if not version_files_match(version_files):
            refuse("version_evidence_changed_during_evaluation")
        report["frozen_gold_sha256"] = frozen_sha256
        report["article_version_source_sha256"] = {
            path.relative_to(root).as_posix(): digest for path, digest in version_files.items() if path != artifact
        }
    report["project_id"] = service.project_id
    report["retrieval_method"] = service.retrieval_method
    report["manifest_sha256"] = manifest_sha256
    report["article_versions_sha256"] = version_binding.get("sha256")
    report["corpus_sha256"] = active_version
    report["gold_file"] = str(gold_path)
    report["gold_sha256"] = gold_sha256
    report["corpus_file_sha256"] = corpus_sha256
    report["documents"] = len(documents)
    report["leakage"] = {"file": str(leakage_path), "sha256": leakage_sha256, "count": 0}
    report["gate"] = release_gate(report, leakage_count=0)

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    except FileExistsError:
        refuse("output_already_exists")
    print(
        json.dumps(
            {
                "output": str(output),
                "mode": report["mode"],
                "not_for_release": report["not_for_release"],
                "cases": report["cases"]["total"],
                "answer_accuracy": report["metrics"]["answer_accuracy"]["value"],
                "over_abstention_rate": report["metrics"]["over_abstention_rate"]["value"],
                "abstention_recall": report["metrics"]["abstention_recall"]["value"],
                "citation_support_rate": report["metrics"]["citation_support_rate"]["value"],
                "high_confidence_errors": report["metrics"]["high_confidence_errors"]["count"],
                "gate_passed": report["gate"]["passed"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
