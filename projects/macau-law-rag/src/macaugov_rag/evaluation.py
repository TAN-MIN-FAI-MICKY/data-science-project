from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .models import Document
from .retrieval import RetrievedChunk, Retriever, unique_document_results


@dataclass(frozen=True)
class RetrievalCase:
    question_id: str
    question: str
    language: str
    expected_documents: frozenset[str]
    answerable: bool = True


def load_cases(path: str | Path, *, reviewed_only: bool = True) -> list[RetrievalCase]:
    cases: list[RetrievalCase] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if reviewed_only and record.get("review_status") != "approved":
                    continue
                if record.get("review_status") == "approved":
                    required_review_fields = {
                        "reference_answer",
                        "expected_source_sections",
                        "corpus_sha256",
                        "reviewed_by",
                        "reviewed_at",
                    }
                    missing = required_review_fields - record.keys()
                    if missing:
                        raise ValueError(
                            f"approved evaluation case at {path}:{line_number} is missing review fields: {sorted(missing)}"
                        )

                cases.append(
                    RetrievalCase(
                        question_id=str(record.get("question_id") or record.get("case_id") or line_number),
                        question=record["question"],
                        language=record["language"],
                        expected_documents=frozenset(record.get("expected_documents", [])),
                        answerable=bool(record.get("answerable", True)),
                    )
                )
            except (KeyError, TypeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Invalid evaluation case at {path}:{line_number}: {exc}") from exc
    return cases


def build_title_candidates(documents: list[Document], count: int = 180) -> list[dict]:
    """Create unreviewed title-based retrieval candidates for human curation."""
    templates = {
        "zh-hans": (
            "关于“{title}”，申请条件和办理方式是什么？",
            "如何查询或办理“{title}”相关服务？",
        ),
        "zh-hant": (
            "關於「{title}」，申請條件和辦理方式是甚麼？",
            "如何查詢或辦理「{title}」相關服務？",
        ),
        "en": (
            "What are the eligibility and application steps for {title}?",
            "How can I find or apply for the {title} service?",
        ),
    }
    candidates: list[dict] = []
    languages = ("zh-hans", "zh-hant", "en")
    for language_index, language in enumerate(languages):
        language_documents = [
            document
            for document in documents
            if document.document_type == "service"
            and "/services/" in document.source_url
            and document.language == language
        ]
        language_documents.sort(key=lambda document: document.document_id)
        quota = count // len(languages) + (1 if language_index < count % len(languages) else 0)
        language_candidates: list[dict] = []
        for variant_index in range(2):
            for document in language_documents:
                if len(language_candidates) >= quota:
                    break
                title = re.sub(
                    r"\s*[–—-]\s*(澳門特別行政區政府入口網站|澳门特别行政区政府入口网站|Macao SAR Government Portal)$",
                    "",
                    document.title,
                ).strip()
                title = re.sub(r"^PS-\s*(?:\d+\s*)?", "", title).strip() or document.title
                question = templates[document.language][variant_index].format(title=title)
                language_candidates.append(
                    {
                        "question_id": f"candidate-{document.document_id}-v{variant_index + 1}",
                        "question": question,
                        "language": document.language,
                        "expected_documents": [document.document_id],
                        "answerable": True,
                        "case_type": "service_title_lookup",
                        "review_status": "needs_review",
                        "source_url": document.source_url,
                    }
                )
            if len(language_candidates) >= quota:
                break
        candidates.extend(language_candidates)
    if len(candidates) < count:
        raise ValueError(f"Requested {count} candidates but only {len(candidates)} can be generated")
    return candidates


def _document_ids(results: Iterable[RetrievedChunk]) -> list[str]:
    seen: set[str] = set()
    document_ids: list[str] = []
    for result in results:
        document_id = result.chunk.document_id
        if document_id not in seen:
            seen.add(document_id)
            document_ids.append(document_id)
    return document_ids


def recall_at_k(results: list[RetrievedChunk], expected: frozenset[str], k: int) -> float:
    if not expected:
        return 0.0
    return float(bool(set(_document_ids(results[:k])) & expected))


def reciprocal_rank(results: list[RetrievedChunk], expected: frozenset[str]) -> float:
    for rank, document_id in enumerate(_document_ids(results), start=1):
        if document_id in expected:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(results: list[RetrievedChunk], expected: frozenset[str], k: int) -> float:
    if not expected:
        return 0.0
    dcg = 0.0
    for rank, document_id in enumerate(_document_ids(results[:k]), start=1):
        if document_id in expected:
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(expected), k)
    ideal_dcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / ideal_dcg if ideal_dcg else 0.0


def evaluate_retriever(retriever: Retriever, cases: list[RetrievalCase], k_values: tuple[int, ...] = (5, 10)) -> dict:
    answerable = [case for case in cases if case.answerable and case.expected_documents]
    report: dict = {"cases": len(cases), "answerable_cases": len(answerable), "metrics": {}}
    candidate_limit = max(k_values) * 10
    rankings = {
        case.question_id: unique_document_results(
            retriever.search(case.question, top_k=candidate_limit), limit=candidate_limit
        )
        for case in answerable
    }
    for k in k_values:
        values = [recall_at_k(rankings[case.question_id], case.expected_documents, k) for case in answerable]
        report["metrics"][f"recall@{k}"] = sum(values) / len(values) if values else 0.0
    ranks = [reciprocal_rank(rankings[case.question_id], case.expected_documents) for case in answerable]
    ndcgs = [ndcg_at_k(rankings[case.question_id], case.expected_documents, max(k_values)) for case in answerable]
    report["metrics"]["mrr"] = sum(ranks) / len(ranks) if ranks else 0.0
    report["metrics"][f"ndcg@{max(k_values)}"] = sum(ndcgs) / len(ndcgs) if ndcgs else 0.0
    return report


def evaluate_abstention(service, cases: list[RetrievalCase]) -> dict:
    unanswerable = [case for case in cases if not case.answerable]
    if not unanswerable:
        return {"unanswerable_cases": 0, "abstention_accuracy": 0.0}
    correct = sum(service.answer(case.question, language=case.language).abstained for case in unanswerable)
    return {"unanswerable_cases": len(unanswerable), "abstention_accuracy": correct / len(unanswerable)}
