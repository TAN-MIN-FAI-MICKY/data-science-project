from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import Document


def corpus_sha256(documents: list[Document]) -> str:
    # Index behaviour can change with identical source bytes after a parser fix.
    # Exclude only observation time, so rechecking unchanged sources is stable.
    payload = json.dumps(
        [document.model_dump(mode="json", exclude={"crawl_time"}) for document in documents],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_manifest(documents: list[Document], *, project_id: str = "law-gazette") -> dict[str, Any]:
    digest = corpus_sha256(documents)
    return {
        "project_id": project_id,
        "schema_version": "2",
        "hash_policy": "canonical-document-json-excluding-crawl-time-v2",
        "corpus_version": f"sha256-{digest[:16]}",
        "generated_at": datetime.now(UTC).isoformat(),
        "document_count": len(documents),
        "languages": sorted({document.language for document in documents}),
        "document_types": sorted({document.document_type for document in documents}),
        "corpus_sha256": digest,
    }


def load_manifest(path: str | Path | None) -> dict[str, Any]:
    if not path:
        return {}
    manifest_path = Path(path)
    if not manifest_path.exists():
        return {}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid corpus manifest: {manifest_path}") from exc
    if not isinstance(data, dict):
        raise TypeError("corpus manifest must be a JSON object")
    return data


def corpus_version(path: str | Path | None, documents: list[Document]) -> str:
    manifest = load_manifest(path)
    expected_hash = corpus_sha256(documents)
    if manifest.get("corpus_sha256") == expected_hash and manifest.get("corpus_version"):
        return str(manifest["corpus_version"])
    return f"sha256-{expected_hash[:16]}"
