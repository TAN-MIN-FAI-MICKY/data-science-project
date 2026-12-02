from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

_LOCAL_SCOPE = "macao_local_law"
_NATIONAL_SCOPE = "national_law_in_macao"
_OFFICIAL_HOSTS = {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo"}
_LAW_NUMBER = re.compile(r"第\s*(\d{1,4}/\d{2,4}(?:/M)?)\s*號法律")


def _identifier(record: dict[str, Any]) -> str:
    if record.get("record_id") == "macao-basic-law" or "澳門特別行政區基本法" in record.get("title", ""):
        return "basic-law"
    match = _LAW_NUMBER.search(record.get("title", ""))
    return match.group(1) if match else "title:" + re.sub(r"[\s《》〈〉]", "", record.get("title", ""))


def build_law_registry(
    inventory_records: list[dict[str, Any]],
    existing_registry: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build law-only fetch entries, retaining stable IDs and vetted metadata."""
    existing_by_identifier: dict[str, dict[str, Any]] = {}
    for source in existing_registry:
        if source.get("document_type") != "law":
            continue
        identifier = _identifier({"title": source.get("title", "")})
        if identifier in existing_by_identifier:
            raise ValueError(f"duplicate legal identifier in existing registry: {identifier}")
        existing_by_identifier[identifier] = source

    result: list[dict[str, Any]] = []
    seen_identifiers: set[str] = set()
    seen_ids: set[str] = set()
    reserved_ids = {str(source["source_id"]) for source in existing_registry if source.get("source_id")}
    for record in inventory_records:
        scope = record.get("scope")
        if scope not in {_LOCAL_SCOPE, _NATIONAL_SCOPE}:
            continue
        # Annex III itself lists titles, not their bodies. Only explicit body selections qualify.
        if scope == _NATIONAL_SCOPE and not record.get("text_selection"):
            continue
        title = str(record.get("title", "")).strip()
        source_url = str(record.get("source_url", "")).strip()
        record_id = str(record.get("record_id", "")).strip()
        if not title or not source_url or not record_id:
            raise ValueError("every local law record must have a title, source_url, and record_id")
        parsed = urlparse(source_url)
        if parsed.scheme != "https" or parsed.hostname not in _OFFICIAL_HOSTS:
            raise ValueError(f"law source is outside the official allowlist: {source_url}")

        identifier = _identifier(record)
        if identifier in seen_identifiers:
            raise ValueError(f"duplicate legal identifier in inventory: {identifier}")
        seen_identifiers.add(identifier)
        prior = existing_by_identifier.get(identifier)
        source = dict(prior or {})
        source_id = str(source.get("source_id") or record_id)
        if not prior and (source_id in reserved_ids or source_id in seen_ids):
            suffix = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:16]
            source_id = f"{record_id}-{suffix}"
        if source_id in seen_ids:
            raise ValueError(f"duplicate source id in generated registry: {source_id}")
        seen_ids.add(source_id)
        source.update(
            {
                "source_id": source_id,
                "url": source.get("url") or source_url,
                "title": source.get("title") or title,
                "language": "zh-hant",
                "department": source.get("department") or "澳門特別行政區政府法務局",
                "document_type": "law",
                "scope": scope,
                "version": source.get("version") or "official law text; legal status and amendment chain unverified",
                "status": source.get("status", "unknown"),
            }
        )
        if scope == _NATIONAL_SCOPE:
            source["url"] = source_url
            source["index_url"] = record.get("index_url")
            source["text_selection"] = dict(record["text_selection"])
        result.append(source)

    if not result:
        raise ValueError("official inventory contains no law body sources")
    return result
