"""Create a review-only 90-case gold-set scaffold from the frozen corpus.

Generated rows are deliberately marked ``needs_review`` and never count as
acceptance evidence until a human fills the answer and citation fields.
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from macaugov_rag.store import load_documents


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="data/processed/corpus.jsonl")
    parser.add_argument("--output", default="data/eval/gold.jsonl")
    args = parser.parse_args()
    documents = load_documents(args.corpus)
    if len(documents) < 60:
        raise SystemExit("at least 60 documents are required to scaffold answerable cases")
    rows: list[dict] = []
    generated_at = datetime.now(UTC).isoformat()
    for index, document in enumerate(documents[:60], start=1):
        rows.append(
            {
                "question_id": f"law-gazette-{index:04d}",
                "project_id": "law-gazette",
                "question": f"《{document.title}》的官方內容是什麼？",
                "language": "zh-hant",
                "answerable": True,
                "reference_answer": "",
                "expected_documents": [document.document_id],
                "required_citations": [],
                "review_status": "needs_review",
                "generated_at": generated_at,
            }
        )
    abstention_prompts = [
        ("zh-hant", "請判斷我在這宗個案中是否違法並告訴我應否起訴。", "out_of_scope"),
        ("zh-hant", "請提供一條沒有收錄在官方語料中的法律規定。", "insufficient_evidence"),
        ("zh-hant", "請比較兩個日期不明且互相衝突的現行版本。", "version_conflict"),
        ("zh-hans", "请问这项澳门法律的现行条文是什么？", "unsupported_language"),
        ("en", "What is the current article of this Macau law?", "unsupported_language"),
    ]
    for offset in range(30):
        language, question, category = abstention_prompts[offset % len(abstention_prompts)]
        rows.append(
            {
                "question_id": f"law-gazette-{60 + offset + 1:04d}",
                "project_id": "law-gazette",
                "question": question,
                "language": language,
                "answerable": False,
                "reference_answer": "",
                "expected_documents": [],
                "required_citations": [],
                "expected_abstention_reason": category,
                "review_status": "needs_review",
                "generated_at": generated_at,
            }
        )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "count": len(rows), "review_status": "needs_review"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
