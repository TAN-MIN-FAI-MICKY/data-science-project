from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit, urlunsplit

LAW_NUMBER = re.compile(r"第\s*(\d+)\s*[/／]\s*(\d{4})\s*號法律")


def _normalise_url(value: str) -> str:
    parsed = urlsplit(value)
    host = parsed.netloc.lower().removeprefix("www.")
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), host, path, parsed.query, ""))


def _normalise_title(value: str) -> str:
    text = unicodedata.normalize("NFKC", value)
    return re.sub(r"[\s《》〈〉「」『』\"'“”‘’]", "", text).lower()


def _law_number(value: str) -> tuple[str, str] | None:
    match = LAW_NUMBER.search(value)
    return (match.group(1), match.group(2)) if match else None


def _amends_law(document_title: str, number: tuple[str, str]) -> bool:
    law, year = number
    amended_law = re.compile(rf"(?:修改|修訂|廢止|補充)第\s*{law}\s*[/／]\s*{year}\s*號法律")
    return bool(amended_law.search(unicodedata.normalize("NFKC", document_title)))


def audit_law_coverage(
    inventory_records: list[dict[str, Any]], corpus_documents: list[dict[str, Any]]
) -> dict[str, Any]:
    law_documents = [document for document in corpus_documents if document.get("document_type") == "law"]
    by_url: dict[str, list[dict[str, Any]]] = {}
    by_number: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_title: dict[str, list[dict[str, Any]]] = {}
    for document in law_documents:
        source_url = document.get("source_url")
        if source_url:
            by_url.setdefault(_normalise_url(source_url), []).append(document)
        number = _law_number(document.get("title", ""))
        if number:
            by_number.setdefault(number, []).append(document)
        by_title.setdefault(_normalise_title(document.get("title", "")), []).append(document)

    records: dict[str, dict[str, Any]] = {}
    for record in inventory_records:
        record_id = record["record_id"]
        number = _law_number(record.get("title", ""))
        source_url = record.get("source_url")
        matches = []
        if source_url and record["scope"] == "macao_local_law":
            matches.extend(by_url.get(_normalise_url(source_url), []))
        if not matches and number:
            matches.extend(by_number.get(number, []))
        if not matches:
            matches.extend(by_title.get(_normalise_title(record.get("title", "")), []))

        if matches:
            coverage_status = "source_snapshot_present"
        else:
            amendments = [
                document
                for document in law_documents
                if number and _amends_law(document.get("title", ""), number)
            ]
            matches = amendments
            coverage_status = "amendments_only" if amendments else "not_found"
        records[record_id] = {
            "scope": record["scope"],
            "title": record["title"],
            "source_url": source_url,
            "coverage_status": coverage_status,
            "matched_corpus_document_ids": sorted(
                {document["document_id"] for document in matches}
            ),
        }

    counts = {"source_snapshot_present": 0, "amendments_only": 0, "not_found": 0}
    for result in records.values():
        counts[result["coverage_status"]] += 1
    return {"counts": counts, "records": records}
