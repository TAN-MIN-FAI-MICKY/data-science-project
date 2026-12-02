from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from macaugov_rag.ingest import decode_html_snapshot as fetch_html_from_bytes
from macaugov_rag.law_corpus import refresh_project_corpus
from macaugov_rag.store import load_documents


def reprocess_snapshot(project_root: Path, snapshot_dir: Path) -> dict[str, object]:
    """Replay saved sources without changing original evidence or registry."""
    snapshot_dir = snapshot_dir.resolve()
    manifest = json.loads((snapshot_dir / "source_manifest.json").read_text(encoding="utf-8"))
    sources = manifest["sources"]
    if not sources or manifest["source_count"] != len(sources):
        raise ValueError("snapshot source count does not match its manifest")
    captured_at = datetime.fromisoformat(manifest["captured_at"])
    registry = []
    saved: dict[str, bytes] = {}
    for source in sources:
        path = (snapshot_dir / source["snapshot_file"]).resolve()
        if not path.is_relative_to(snapshot_dir):
            raise ValueError("snapshot file escapes its evidence directory")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != source["sha256"] or len(raw) != source["bytes"]:
            raise ValueError(f"snapshot integrity hash mismatch: {source['source_id']}")
        if source["url"] in saved:
            raise ValueError("snapshot contains duplicate source URL")
        saved[source["url"]] = raw
        registry.append({
            **{key: source[key] for key in (
                "source_id", "url", "title", "department", "published_date",
                "effective_date", "last_updated", "version",
                "scope", "text_selection", "index_url",
            ) if key in source},
            "language": "zh-hant", "document_type": "law", "status": "unknown",
        })

    def fetch_saved(url: str, timeout: int = 30) -> tuple[str, bytes]:
        return fetch_html_from_bytes(saved[url])

    with tempfile.TemporaryDirectory(prefix="law-snapshot-replay-") as temporary:
        registry_path = Path(temporary) / "registry.json"
        registry_path.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
        result = refresh_project_corpus(
            project_root, registry_path=registry_path, fetcher=fetch_saved,
            request_interval=0, now=captured_at,
        )
    documents = load_documents(project_root / "data/processed/corpus.jsonl")
    return {
        "corpus_version": result["corpus_version"],
        "documents": len(documents),
        "retrieval_eligible": sum(document.retrieval_eligible for document in documents),
        "metadata_only": sum(not document.retrieval_eligible for document in documents),
        "statuses": {status: sum(document.status == status for document in documents)
                     for status in sorted({document.status for document in documents})},
        "previous_corpus_backup": result["corpus_backup"],
        "previous_manifest_backup": result["manifest_backup"],
        "source_snapshot_dir": str(snapshot_dir),
        "reprocessed_snapshot_dir": result["raw_snapshot_dir"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Reprocess saved official law snapshots without network access")
    parser.add_argument("snapshot_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(reprocess_snapshot(PROJECT_ROOT, args.snapshot_dir.resolve()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
