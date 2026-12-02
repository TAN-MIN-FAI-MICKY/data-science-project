from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from macaugov_rag.evaluation import evaluate_abstention, evaluate_retriever, load_cases
from macaugov_rag.retrieval import build_retriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks, load_documents


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluate MacauGov-RAG retrieval baselines")
    parser.add_argument("--data", default="data/processed/corpus.jsonl")
    parser.add_argument("--cases", default="data/eval/gold.manual.jsonl")
    parser.add_argument("--include-unreviewed", action="store_true", help="debug only; never use for acceptance")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    documents = load_documents(root / args.data)
    chunks = build_chunks(documents)
    cases = load_cases(root / args.cases, reviewed_only=not args.include_unreviewed)
    if not cases:
        print(json.dumps({"status": "blocked", "reason": "no human-reviewed cases available"}, ensure_ascii=False, indent=2))
        return
    reports = {
        name: evaluate_retriever(build_retriever(chunks, name), cases)
        for name in ("keyword", "bm25", "tfidf", "hybrid")
    }
    reports["abstention"] = evaluate_abstention(QaService(build_retriever(chunks, "hybrid")), cases)
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
