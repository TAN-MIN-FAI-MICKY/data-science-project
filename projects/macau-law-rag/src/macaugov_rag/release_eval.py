from __future__ import annotations

"""Release-grade evaluation harness.

The previous evaluation loop could not prove accuracy: benchmark questions were
generated from document titles, so the expected document was recoverable by
string matching, and the reference answer was sliced out of that same document.
This module scores only human-authored gold cases that have passed a leakage
check, and it fails closed when the case set and the corpus disagree.

Every number it emits carries a Wilson 95% interval and a denominator, so a
report cannot present a bare percentage as if it were a measured capability.
"""

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from .articles import ArticleNumber, section_article_number
from .text import normalize_text, tokenize

# A confidence at or above this value is a claim strong enough that being wrong
# must be reported separately instead of averaged away.
CONFIDENCE_HIGH = 0.8
# A cited sentence counts as supported when at least this share of its terms
# appears in the excerpt it cites.
CITATION_SUPPORT_THRESHOLD = 0.5
# Minimum gold cases per language before a metric may be shown to anyone.
MIN_CASES_PER_LANGUAGE = 20
_CITATION_MARKER = re.compile(r"\[(\d+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？；])|(?<=[.!?;])\s+|\n")


@dataclass(frozen=True)
class GoldCase:
    case_id: str
    question: str
    language: str
    answerable: bool
    expected_answer_terms: tuple[str, ...] = ()
    expected_documents: frozenset[str] = field(default_factory=frozenset)
    expected_abstain_reason: str | None = None
    corpus_sha256: str = ""
    review_status: str = "draft"
    reviewed_by: str = ""
    reviewed_at: str = ""
    source_url_checked: str = ""
    acceptance_card: str | None = None
    notes: str = ""
    expected_article: ArticleNumber | None = None
    requested_date: date | None = None
    expected_version_source_sha256: str | None = None
    expected_source: tuple[str, str, tuple[int, ...]] | None = None


_REQUIRED_FIELDS = (
    "case_id",
    "question",
    "language",
    "answerable",
    "review_status",
    "corpus_sha256",
)
_APPROVED_FIELDS = (
    "source_url_checked",
    "reviewed_by",
    "reviewed_at",
)


def _normalized_term(term: object) -> str:
    if not isinstance(term, str):
        return ""
    normalized = normalize_text(term)
    return normalized if any(char.isalnum() for char in normalized) else ""


def valid_answer_terms(terms: object) -> bool:
    return isinstance(terms, list) and bool(terms) and all(_normalized_term(term) for term in terms)


def load_gold(
    path: str | Path,
    corpus_sha256: str,
    mode: str = "release",
) -> list[GoldCase]:
    """Load gold cases, refusing anything that cannot be trusted.

    ``mode="release"`` requires approved cases bound to the active corpus.
    ``mode="pilot"`` allows drafts so the tooling itself can be exercised before
    the human review is finished; such a report is marked not-for-release.
    """
    if mode not in {"release", "pilot"}:
        raise ValueError(f"unknown evaluation mode: {mode}")
    path = Path(path)
    cases: list[GoldCase] = []
    problems: list[str] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            missing = [name for name in _REQUIRED_FIELDS if name not in record]
            if missing:
                raise ValueError(f"{path}:{line_number} is missing fields: {missing}")
            status = str(record.get("review_status", ""))
            raw_article = record.get("expected_article_for_review")
            if raw_article is None:
                article = None
            elif ((type(raw_article) is int and raw_article > 0)
                  or (isinstance(raw_article, str) and re.fullmatch(r"[1-9]\d*-[A-Z]", raw_article))):
                article = raw_article
            else:
                raise ValueError(f"{path}:{line_number} has an invalid expected article number")
            raw_day = record.get("requested_date")
            try:
                requested_date = date.fromisoformat(raw_day) if raw_day is not None else None
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number} has an invalid requested date") from exc
            version_hash = record.get("candidate_source_sha256") if requested_date and record.get("answerable") else None
            if version_hash is not None and (not isinstance(version_hash, str)
                                             or not re.fullmatch(r"[a-f0-9]{64}", version_hash)):
                raise ValueError(f"{path}:{line_number} has an invalid version source fingerprint")
            raw_terms = record.get("expected_answer_terms")
            if mode == "release":
                if status != "approved":
                    problems.append(f"{record['case_id']}: review_status={status!r}")
                for name in _APPROVED_FIELDS:
                    if not isinstance(record.get(name), str) or not record[name].strip():
                        problems.append(f"{record['case_id']}: empty {name}")
                recorded_hash = str(record.get("corpus_sha256", ""))
                if recorded_hash != corpus_sha256:
                    problems.append(
                        f"{record['case_id']}: corpus_sha256={recorded_hash[:12]}… "
                        f"does not match active {corpus_sha256[:12]}…"
                    )
                if record.get("answerable") and (article is None or not record.get("expected_documents")):
                    problems.append(f"{record['case_id']}: answerable case needs its expected law and article")
                if record.get("answerable") and requested_date and version_hash is None:
                    problems.append(f"{record['case_id']}: dated answer needs a version source fingerprint")
                if record.get("answerable") and not valid_answer_terms(raw_terms):
                    problems.append(f"{record['case_id']}: answerable case has missing or invalid expected_answer_terms")
                if not record.get("answerable") and not record.get("expected_abstain_reason"):
                    problems.append(f"{record['case_id']}: unanswerable case without expected_abstain_reason")
            cases.append(
                GoldCase(
                    case_id=str(record["case_id"]),
                    question=str(record["question"]),
                    language=str(record["language"]),
                    answerable=bool(record["answerable"]),
                    expected_answer_terms=tuple(raw_terms) if isinstance(raw_terms, list) else (),
                    expected_documents=frozenset(record.get("expected_documents") or ()),
                    expected_abstain_reason=record.get("expected_abstain_reason"),
                    corpus_sha256=str(record.get("corpus_sha256", "")),
                    review_status=status,
                    reviewed_by=str(record.get("reviewed_by", "")),
                    reviewed_at=str(record.get("reviewed_at", "")),
                    source_url_checked=str(record.get("source_url_checked", "")),
                    acceptance_card=record.get("acceptance_card"),
                    notes=str(record.get("notes", "")),
                    expected_article=article,
                    requested_date=requested_date,
                    expected_version_source_sha256=version_hash,
                )
            )
    if not cases:
        raise ValueError(f"no gold cases found in {path}")
    if problems:
        raise ValueError(
            f"{path} is not releasable ({len(problems)} problems):\n  " + "\n  ".join(problems[:40])
        )
    return cases


def term_hits(answer: str, terms: tuple[str, ...]) -> list[bool]:
    """Return which required facts appear literally in the answer."""
    haystack = normalize_text(answer)
    return [bool(term and term in haystack) for term in map(_normalized_term, terms)]


def _overlap(source: str, target: str) -> float:
    source_tokens = set(tokenize(source))
    if not source_tokens:
        return 0.0
    return len(source_tokens & set(tokenize(target))) / len(source_tokens)


def citation_support(answer: str, citations: list[Any]) -> tuple[float, int]:
    """Measure whether each cited sentence is actually backed by its excerpt.

    ``citations_are_valid`` only proves a sentence carries a citation marker.
    This proves the cited excerpt shares the sentence's content, which is the
    claim a reader cares about.
    """
    supported = 0
    checked = 0
    for segment in _SENTENCE_SPLIT.split(answer):
        if not segment or not segment.strip():
            continue
        markers = [int(match) for match in _CITATION_MARKER.findall(segment)]
        body = _CITATION_MARKER.sub("", segment).strip(" \t\r\n-•*")
        if not body or not markers:
            continue
        checked += 1
        excerpts = [
            str(citations[marker - 1].snippet)
            for marker in markers
            if 1 <= marker <= len(citations)
        ]
        if excerpts and max(_overlap(body, excerpt) for excerpt in excerpts) >= CITATION_SUPPORT_THRESHOLD:
            supported += 1
    return (supported / checked if checked else 0.0), checked


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval, which stays sane at 0% and 100%."""
    if total <= 0:
        return (0.0, 0.0)
    proportion = successes / total
    denominator = 1 + z * z / total
    centre = (proportion + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total * total)) / denominator
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _ratio(name: str, hits: int, total: int) -> dict[str, Any]:
    low, high = wilson_interval(hits, total)
    return {
        "name": name,
        "hits": hits,
        "n": total,
        "value": round(hits / total, 4) if total else None,
        "ci95": [round(low, 4), round(high, 4)],
    }


def fit_calibration(samples: list[tuple[float, bool]], bins: int = 10) -> list[dict[str, Any]]:
    """Map retrieval scores to observed accuracy so confidence means something."""
    table: list[dict[str, Any]] = []
    for index in range(bins):
        lower = index / bins
        upper = (index + 1) / bins
        bucket = [
            correct
            for score, correct in samples
            if (lower <= score < upper) or (index == bins - 1 and score >= upper)
        ]
        table.append(
            {
                "lower": round(lower, 2),
                "upper": round(upper, 2),
                "n": len(bucket),
                "observed_accuracy": round(sum(bucket) / len(bucket), 4) if bucket else None,
            }
        )
    return table


def apply_calibration(score: float, table: list[dict[str, Any]] | None) -> float:
    """Return the observed accuracy of the bucket this score falls into."""
    if not table:
        return score
    for row in table:
        if row["lower"] <= score < row["upper"] or (row["upper"] >= 1.0 and score >= row["upper"]):
            if row["observed_accuracy"] is not None:
                return float(row["observed_accuracy"])
            return score
    return score



def _expected_answer_evidence(case: GoldCase, result: Any) -> bool:
    day = case.requested_date
    if day and (result.query_period_start != day or result.query_period_end != day):
        return False
    if case.expected_article is None and day is None and case.expected_source is None:
        # Legacy pilot rows predate article-level annotations.
        return not case.expected_documents or any(c.document_id in case.expected_documents for c in result.citations)
    matched = False
    for citation in result.citations:
        identity_ok = (
            (not case.expected_documents or citation.document_id in case.expected_documents)
            and citation.complete_article
            and (case.expected_article is None or section_article_number(citation.section) == case.expected_article)
            and (not day or (citation.effective_from and citation.effective_from <= day
                            and (citation.effective_until is None or day < citation.effective_until)
                            and citation.version_verified_through and day <= citation.version_verified_through))
            and (not case.expected_version_source_sha256 or citation.source_sha256 == case.expected_version_source_sha256)
            and (not case.expected_source or (citation.source_url, citation.source_sha256,
                                              tuple(citation.source_pages or ())) == case.expected_source)
        )
        if not identity_ok:
            # A matching citation must not hide conflicting evidence on a source-bound case.
            if case.expected_source:
                return False
            continue
        matched = matched or all(term_hits(citation.snippet, case.expected_answer_terms))
    return matched


def evaluate(
    service: Any,
    cases: list[GoldCase],
    mode: str = "release",
    calibration: list[dict[str, Any]] | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Run every gold case and produce an auditable report."""
    answerable_total = 0
    answerable_correct = 0
    answerable_abstained = 0
    unanswerable_total = 0
    unanswerable_correct = 0
    abstain_total = 0
    abstain_correct = 0
    high_confidence_errors = 0
    supported_sentences = 0
    checked_sentences = 0
    latencies: list[float] = []
    calibration_samples: list[tuple[float, bool]] = []
    failures: list[dict[str, Any]] = []
    critical_evidence_errors: list[dict[str, str]] = []
    card_results: dict[str, dict[str, Any]] = {}
    by_language: dict[str, dict[str, int]] = {}

    for case in cases:
        started = time.perf_counter()
        result = service.answer(case.question, language=case.language, top_k=top_k)
        latencies.append((time.perf_counter() - started) * 1000)
        cited = {citation.document_id for citation in result.citations}
        raw_score = float(result.confidence or 0.0)
        confidence = apply_calibration(raw_score, calibration)
        language_counter = by_language.setdefault(case.language, {"total": 0, "correct": 0})
        language_counter["total"] += 1

        critical_error = None
        if case.answerable:
            answerable_total += 1
            hits = term_hits(result.answer, case.expected_answer_terms)
            evidence_ok = not result.abstained and _expected_answer_evidence(case, result)
            if result.abstained:
                answerable_abstained += 1
            elif not evidence_ok:
                critical_error = "answer_evidence_mismatch"
            correct = all(hits) and evidence_ok
            if correct:
                answerable_correct += 1
                language_counter["correct"] += 1
            if not result.abstained:
                rate, checked = citation_support(result.answer, list(result.citations))
                if checked:
                    supported_sentences += round(rate * checked)
                    checked_sentences += checked
        else:
            unanswerable_total += 1
            reason_ok = case.expected_abstain_reason is None or result.reason == case.expected_abstain_reason
            correct = bool(result.abstained) and not result.citations and reason_ok
            if not result.abstained:
                critical_error = "answered_refusal_case"
            elif result.citations:
                critical_error = "refusal_has_citations"
            elif not reason_ok:
                critical_error = "refusal_reason_mismatch"
            if correct:
                unanswerable_correct += 1
                language_counter["correct"] += 1
        if critical_error:
            critical_evidence_errors.append({"case_id": case.case_id, "reason": critical_error})
        if result.abstained:
            abstain_total += 1
            if not case.answerable:
                abstain_correct += 1

        high_confidence_error = (not correct) and confidence >= CONFIDENCE_HIGH
        if high_confidence_error:
            high_confidence_errors += 1
        if case.answerable:
            calibration_samples.append((raw_score, correct))
        if not correct:
            failures.append(
                {
                    "case_id": case.case_id,
                    "card": case.acceptance_card,
                    "question": case.question,
                    "language": case.language,
                    "answerable": case.answerable,
                    "answer": result.answer,
                    "abstained": result.abstained,
                    "reason": result.reason,
                    "confidence_raw": round(raw_score, 4),
                    "confidence_calibrated": round(confidence, 4),
                    "expected_terms": list(case.expected_answer_terms),
                    "missing_terms": [
                        term
                        for term, hit in zip(case.expected_answer_terms, term_hits(result.answer, case.expected_answer_terms), strict=True)
                        if not hit
                    ],
                    "cited": sorted(cited)[:3],
                    "expected_documents": sorted(case.expected_documents)[:3],
                    "expected_article": case.expected_article,
                    "requested_date": case.requested_date.isoformat() if case.requested_date else None,
                    "expected_evidence_matched": evidence_ok if case.answerable else None,
                    "high_confidence_error": high_confidence_error,
                }
            )
        if case.acceptance_card:
            card_results[case.acceptance_card] = {
                "card": case.acceptance_card,
                "case_id": case.case_id,
                "question": case.question,
                "passed": correct and not high_confidence_error,
                "answer": result.answer[:400],
            }

    metrics = {
        "answer_accuracy": _ratio("answer_accuracy", answerable_correct, answerable_total),
        "over_abstention_rate": _ratio("over_abstention_rate", answerable_abstained, answerable_total),
        "abstention_recall": _ratio("abstention_recall", unanswerable_correct, unanswerable_total),
        "abstention_precision": _ratio("abstention_precision", abstain_correct, abstain_total),
        "citation_support_rate": _ratio("citation_support_rate", supported_sentences, checked_sentences),
        "high_confidence_errors": {
            "name": "high_confidence_errors",
            "count": high_confidence_errors,
            "threshold": 0.0,
            "passed": high_confidence_errors == 0,
        },
    }
    languages = sorted(by_language)
    undersized = [name for name in languages if by_language[name]["total"] < MIN_CASES_PER_LANGUAGE]
    return {
        "mode": mode,
        "not_for_release": mode != "release",
        "generated_at": datetime.now(UTC).isoformat(),
        "cases": {
            "total": len(cases),
            "answerable": answerable_total,
            "unanswerable": unanswerable_total,
            "by_language": by_language,
            "undersized_languages": undersized,
        },
        "metrics": metrics,
        "calibration": calibration,
        "acceptance_cards": sorted(card_results.values(), key=lambda item: item["card"]),
        "failures": failures,
        "critical_evidence_errors": critical_evidence_errors,
        "latency_ms": {
            "median": round(sorted(latencies)[len(latencies) // 2], 1) if latencies else None,
            "p95": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 1) if latencies else None,
        },
    }


def evaluate_abstention_only(service: Any, cases: list[GoldCase], top_k: int = 5) -> dict[str, Any]:
    """Convenience wrapper used by adversarial sets that are all unanswerable."""
    return evaluate(service, cases, mode="pilot", top_k=top_k)


RELEASE_THRESHOLDS = {
    "answer_accuracy": 0.90,
    "answer_accuracy_ci_lower": 0.85,
    "over_abstention_rate": 0.10,
    "abstention_recall": 0.90,
    "abstention_precision": 0.90,
    "citation_support_rate": 0.95,
    "high_confidence_errors": 0.0,
}


def release_gate(report: dict[str, Any], leakage_count: int = 0) -> dict[str, Any]:
    """Apply the publication gate; any miss keeps the project IN_PROGRESS.

    The gate reads the report only. It never reads intent, effort, or how close
    a value is to its threshold: a miss is a miss.
    """
    checks: list[dict[str, Any]] = []
    metrics = report["metrics"]

    def check(name: str, value: float | None, threshold: float, comparison: str) -> None:
        if value is None:
            checks.append({"check": name, "value": None, "threshold": threshold, "passed": False, "note": "no data"})
            return
        passed = value >= threshold if comparison == ">=" else value <= threshold
        checks.append(
            {"check": name, "value": round(float(value), 4), "threshold": threshold, "passed": passed}
        )

    check("leakage_count", leakage_count, 0, "<=")
    accuracy = metrics["answer_accuracy"]
    check("answer_accuracy", accuracy["value"], RELEASE_THRESHOLDS["answer_accuracy"], ">=")
    check("answer_accuracy_ci_lower", accuracy["ci95"][0] if accuracy["n"] else None, RELEASE_THRESHOLDS["answer_accuracy_ci_lower"], ">=")
    check("over_abstention_rate", metrics["over_abstention_rate"]["value"], RELEASE_THRESHOLDS["over_abstention_rate"], "<=")
    check("abstention_recall", metrics["abstention_recall"]["value"], RELEASE_THRESHOLDS["abstention_recall"], ">=")
    check("abstention_precision", metrics["abstention_precision"]["value"], RELEASE_THRESHOLDS["abstention_precision"], ">=")
    check("citation_support_rate", metrics["citation_support_rate"]["value"], RELEASE_THRESHOLDS["citation_support_rate"], ">=")
    check("high_confidence_errors", metrics["high_confidence_errors"]["count"], 0, "<=")

    critical_errors = report.get("critical_evidence_errors")
    check("critical_evidence_errors", len(critical_errors) if isinstance(critical_errors, list) else None, 0, "<=")

    undersized = report["cases"]["undersized_languages"]
    checks.append(
        {
            "check": "min_cases_per_language",
            "value": MIN_CASES_PER_LANGUAGE if not undersized else 0,
            "threshold": MIN_CASES_PER_LANGUAGE,
            "passed": not undersized,
            "note": f"undersized: {undersized}" if undersized else "",
        }
    )
    failed_cards = [card for card in report["acceptance_cards"] if not card["passed"]]
    checks.append(
        {
            "check": "acceptance_cards",
            "value": len(failed_cards),
            "threshold": 0,
            "passed": not failed_cards,
            "note": ", ".join(card["card"] for card in failed_cards),
        }
    )
    checks.append(
        {
            "check": "report_is_release_grade",
            "value": 0 if report.get("not_for_release") else 1,
            "threshold": 1,
            "passed": not report.get("not_for_release", True),
        }
    )
    return {"passed": all(item["passed"] for item in checks), "checks": checks}


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
