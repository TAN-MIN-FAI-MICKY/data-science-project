from __future__ import annotations

"""Measure end-to-end answer quality, not just retriever ranking.

The retriever benchmark answers "is the right document somewhere in the top
k". Users ask a different question: did the service cite the right document,
or correctly refuse? This script measures the latter, including latency.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

from macaugov_rag.manifest import corpus_version
from macaugov_rag.reranking import LexicalReranker
from macaugov_rag.retrieval import build_retriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks, load_documents


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluate end-to-end answers")
    parser.add_argument("--data", default="data/processed/corpus.jsonl")
    parser.add_argument("--cases", default="data/eval/probes.jsonl")
    parser.add_argument("--output", default="data/eval/answer_report.json")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    documents = load_documents(root / args.data)
    chunks = build_chunks(documents)
    service = QaService(
        build_retriever(chunks, "hybrid"),
        reranker=LexicalReranker(),
        chunks=chunks,
        corpus_version=corpus_version(root / "data" / "processed" / "manifest.json", documents),
    )
    cases = [json.loads(line) for line in (root / args.cases).read_text(encoding="utf-8").splitlines() if line.strip()]
    hit = 0
    answerable = 0
    abstained_correctly = 0
    unanswerable = 0
    citations_returned = 0
    latencies: list[float] = []
    misses: list[dict] = []
    for case in cases:
        started = time.perf_counter()
        result = service.answer(case["question"], language=case.get("language"))
        latencies.append((time.perf_counter() - started) * 1000)
        cited = {citation.document_id for citation in result.citations}
        citations_returned += len(result.citations)
        if case.get("answerable", True):
            answerable += 1
            expected = set(case.get("expected_documents") or [])
            if cited & expected:
                hit += 1
            else:
                misses.append({"question": case["question"], "expected": sorted(expected)[:2], "cited": sorted(cited)[:2]})
        else:
            unanswerable += 1
            if result.abstained:
                abstained_correctly += 1
            else:
                misses.append({"question": case["question"], "expected": ["<abstain>"], "cited": sorted(cited)[:2]})
    report = {
        "cases": len(cases),
        "answerable_cases": answerable,
        "answer_hit_rate": round(hit / answerable, 4) if answerable else None,
        "unanswerable_cases": unanswerable,
        "abstention_accuracy": round(abstained_correctly / unanswerable, 4) if unanswerable else None,
        "avg_citations": round(citations_returned / len(cases), 2) if cases else 0,
        "latency_ms_median": round(statistics.median(latencies), 1) if latencies else None,
        "latency_ms_p95": round(sorted(latencies)[int(len(latencies) * 0.95) - 1], 1) if latencies else None,
        "miss_samples": misses[:8],
    }
    (root / args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()