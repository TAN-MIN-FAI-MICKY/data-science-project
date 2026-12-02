from __future__ import annotations

"""Build a corpus-derived benchmark for regression and method comparison.

Questions are generated from records already in the corpus, so the expected
document is mechanically checkable. This is NOT the human-reviewed gold set a
release needs; it exists so retrieval changes can be measured instead of
argued about.
"""

import argparse
import json
import random
import sys
from pathlib import Path

from macaugov_rag.manifest import corpus_version
from macaugov_rag.store import load_documents


def _title(value: str, limit: int = 70) -> str:
    return " ".join(value.split())[:limit]


def _questions(title: str) -> list[str]:
    cleaned = title.replace("公報 - ", "")
    questions = [f"《{cleaned}》的官方內容是甚麼？"]
    if "基本法" in cleaned:
        questions.append("澳門基本法第一條規定了甚麼？")
        questions.append("澳門基本法第二十一條")
    return questions


ABSTAIN_QUESTIONS = {
    "zh-hant": [
        "我的案件會不會被判違法？",
        "最近有甚麼新的法律草案？",
        "2025年澳門入境旅客有多少？",
        "第一條的內容是什麼？",
    ],
    "zh-hans": ["我的案件会不会被判违法？"],
    "en": ["What does this law say?"],
}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Generate a corpus-derived benchmark")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--output", default="data/eval/probes.jsonl")
    parser.add_argument("--max-per-language", type=int, default=40)
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    documents = load_documents(root / "data" / "processed" / "corpus.jsonl")
    version = corpus_version(root / "data" / "processed" / "manifest.json", documents)
    cases: list[dict] = []
    for language in ("zh-hant", "zh-hans", "en"):
        pool = [document for document in documents if document.language == language]
        pool.sort(key=lambda document: document.document_id)
        rng = random.Random(f"{version}:{language}")
        if len(pool) > args.max_per_language:
            pool = rng.sample(pool, args.max_per_language)
        for document in pool:
            for question in _questions(_title(document.title)):
                cases.append(
                    {
                        "question_id": f"derived-{language}-{document.document_id}-{len(cases)}",
                        "question": question,
                        "language": language,
                        "answerable": True,
                        "expected_documents": [document.document_id],
                        "review_status": "regression_only",
                        "corpus_sha256": version,
                    }
                )
        for index, question in enumerate(ABSTAIN_QUESTIONS.get(language, []), start=1):
            cases.append(
                {
                    "question_id": f"abstain-{language}-{index}",
                    "question": question,
                    "language": language,
                    "answerable": False,
                    "expected_documents": [],
                    "review_status": "regression_only",
                    "corpus_sha256": version,
                }
            )
    output = root / args.output
    output.write_text("\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "cases": len(cases), "corpus_version": version, "project": "law-gazette"}, ensure_ascii=False))


if __name__ == "__main__":
    main()