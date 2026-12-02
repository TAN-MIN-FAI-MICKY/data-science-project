from __future__ import annotations

"""Detect answer leakage in a gold set before it can produce metrics.

A benchmark question that contains the target document's title, its identifier,
or the very fact it is supposed to prove the system can find is not a test.
It is a string-matching exercise. This checker is the entry gate for
``release_eval``: if any case leaks, no metrics are produced at all.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from macaugov_rag.release_eval import sha256_file
from macaugov_rag.store import load_documents
from macaugov_rag.text import normalize_text, tokenize

# Naming the service under test is normal: a resident knows what they want and
# does not know how to get it. Leakage is the question reproducing the title as
# a whole, so the rule measures title coverage rather than any shared run.
TITLE_COVERAGE_LIMIT = 0.9
MIN_TITLE_TOKENS = 4
# Sharing this share of a question's terms with the target body means the
# question was copied from the document rather than written by a user.
BODY_OVERLAP_LIMIT = 0.8
# Longest common substring, as a share of question length, that signals copying.
LCS_SHARE_LIMIT = 0.6
# Identifiers shorter than this are ambiguous and excluded from the check.
ID_FRAGMENT = 6
# Questions that are this similar are the same test asked twice.
DUPLICATE_LIMIT = 0.9

_CJK_BLOCK = re.compile(r"[\u3400-\u9fff]+")
_LATIN_WORD = re.compile(r"[a-z0-9]+")
# Naming the dataset or service is a query parameter, not an answer: a resident
# must say what they are asking about. Leakage only occurs when the question is
# the title itself and carries no question of its own.
_INTENT_MARKERS = (
    "甚麼", "什麼", "什么", "如何", "怎樣", "怎样", "哪個", "哪个", "哪裡", "哪里",
    "幾", "几", "是否", "可否", "可以", "需要", "要帶", "嗎", "呢", "多少",
    "what", "how", "which", "when", "where", "who", "why", "?", "？",
)


def _has_intent(question: str) -> bool:
    lowered = normalize_text(question)
    return any(marker in lowered or marker in question for marker in _INTENT_MARKERS)


def _longest_common_substring(first: str, second: str) -> int:
    """Length of the longest shared contiguous run, capped by memory to one row."""
    if not first or not second:
        return 0
    previous = [0] * (len(second) + 1)
    best = 0
    for char in first:
        current = [0] * (len(second) + 1)
        for index, other in enumerate(second, start=1):
            if char == other:
                current[index] = previous[index - 1] + 1
                best = max(best, current[index])
        previous = current
    return best


def _id_fragments(identifier: str, size: int) -> set[str]:
    normalized = identifier.lower()
    return {normalized[index : index + size] for index in range(len(normalized) - size + 1)}


def _jaccard(first: str, second: str) -> float:
    left = set(tokenize(first))
    right = set(tokenize(second))
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def check_case(case: dict, documents: dict) -> list[dict]:
    """Return every leakage violation found in one case."""
    violations: list[dict] = []
    question = str(case.get("question", ""))
    if not question.strip():
        return [{"rule": "L0", "detail": "empty question"}]

    expected_terms = [str(term) for term in case.get("expected_answer_terms") or () if str(term).strip()]
    expected_documents = [str(item) for item in case.get("expected_documents") or ()]

    for term in expected_terms:
        if normalize_text(term) and normalize_text(term) in normalize_text(question):
            violations.append(
                {"rule": "L3", "detail": f"question contains its own required fact {term!r}"}
            )

    for document_id in expected_documents:
        for fragment in _id_fragments(document_id, ID_FRAGMENT):
            if fragment in question.lower():
                violations.append({"rule": "L2", "detail": f"question contains id fragment {fragment!r}"})
                break

    for document_id in expected_documents:
        document = documents.get(document_id)
        if document is None:
            violations.append({"rule": "L0", "detail": f"expected document {document_id!r} not in corpus"})
            continue
        title = str(document.title)
        title_tokens = set(tokenize(title))
        question_tokens = set(tokenize(question))
        coverage = len(title_tokens & question_tokens) / len(title_tokens) if len(title_tokens) >= MIN_TITLE_TOKENS else 0.0
        if coverage >= TITLE_COVERAGE_LIMIT and not _has_intent(question):
            violations.append(
                {"rule": "L1", "detail": f"question is the document title ({coverage:.0%}) with no question of its own"}
            )

        body = normalize_text(str(document.text))
        overlap = _overlap_ratio(question, body)
        if overlap >= BODY_OVERLAP_LIMIT:
            violations.append({"rule": "L4", "detail": f"question reuses {overlap:.0%} of its terms from the body"})
        shared_run = _longest_common_substring(normalize_text(question), body)
        if shared_run and shared_run / max(1, len(normalize_text(question))) >= LCS_SHARE_LIMIT:
            violations.append({"rule": "L4", "detail": f"question copies {shared_run} consecutive characters"})
    return violations


def _overlap_ratio(question: str, body: str) -> float:
    question_tokens = set(tokenize(question))
    if not question_tokens:
        return 0.0
    return len(question_tokens & set(tokenize(body))) / len(question_tokens)


def check_file(path: str | Path, corpus_path: str | Path, strict: bool) -> dict:
    path = Path(path).resolve()
    corpus_path = Path(corpus_path).resolve()
    gold_sha256 = sha256_file(path)
    corpus_sha256 = sha256_file(corpus_path)
    documents = {document.document_id: document for document in load_documents(corpus_path)}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    results: list[dict] = []
    seen: list[tuple[str, str]] = []
    for record in records:
        violations = check_case(record, documents)
        for previous_id, previous_question in seen:
            similarity = _jaccard(str(record.get("question", "")), previous_question)
            if similarity >= DUPLICATE_LIMIT:
                violations.append(
                    {"rule": "L5", "detail": f"near-duplicate of {previous_id} ({similarity:.0%})"}
                )
                break
        seen.append((str(record.get("case_id", "?")), str(record.get("question", ""))))
        results.append(
            {
                "case_id": record.get("case_id") or record.get("question_id"),
                "accepted": not violations,
                "violations": violations,
            }
        )
    rejected = [item for item in results if not item["accepted"]]
    if gold_sha256 != sha256_file(path) or corpus_sha256 != sha256_file(corpus_path):
        raise ValueError("leakage check inputs changed during evaluation")
    report = {
        "file": str(path),
        "corpus": str(corpus_path),
        "gold_file_sha256": gold_sha256,
        "corpus_file_sha256": corpus_sha256,
        "cases": len(results),
        "accepted": len(results) - len(rejected),
        "rejected": len(rejected),
        "leakage_count": len(rejected),
        "strict": strict,
        "rejected_cases": rejected,
    }
    return report


def refuse_existing_output() -> None:
    print(json.dumps({"status": "refused", "reason": "output_already_exists"}))
    raise SystemExit(2) from None


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Detect answer leakage in a gold set")
    parser.add_argument("--gold", default="data/eval/gold.manual.jsonl")
    parser.add_argument("--corpus", default="data/processed/corpus.jsonl")
    parser.add_argument("--output", default="data/eval/leakage_report.json")
    parser.add_argument("--strict", action="store_true", help="exit non-zero when any case leaks")
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        refuse_existing_output()
    report = check_file(args.gold, args.corpus, strict=args.strict)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    except FileExistsError:
        refuse_existing_output()
    summary = {key: report[key] for key in ("cases", "accepted", "rejected", "leakage_count")}
    print(json.dumps(summary, ensure_ascii=False))
    if report["rejected"]:
        for item in report["rejected_cases"][:10]:
            print(json.dumps(item, ensure_ascii=False))
    if args.strict and report["rejected"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
