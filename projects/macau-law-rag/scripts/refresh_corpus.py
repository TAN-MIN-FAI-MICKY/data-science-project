from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import uuid
from pathlib import Path

from macaugov_rag.config import Settings
from macaugov_rag.ingest import crawl_registry
from macaugov_rag.store import (
    load_documents,
    merge_document_versions,
    publish_corpus_atomic,
    rollback_corpus,
)


def _write_jsonl(path: Path, documents) -> None:
    path.write_text(
        "\n".join(json.dumps(document.model_dump(mode="json"), ensure_ascii=False) for document in documents) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh service and law corpus with atomic publication")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--max-services-per-language", type=int, default=100)
    parser.add_argument("--request-interval", type=float, default=0.5)
    parser.add_argument("--skip-laws", action="store_true")
    parser.add_argument("--rollback", action="store_true", help="restore corpus.jsonl.bak and stop")
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    processed = root / "data" / "processed"
    processed.mkdir(parents=True, exist_ok=True)
    target = processed / "corpus.jsonl"
    if args.rollback:
        rollback_corpus(target, manifest_path=processed / "manifest.json")
        print(json.dumps({"status": "rolled_back", "target": str(target)}, ensure_ascii=False))
        return
    raw_root = root / "data" / "raw" / f"refresh-{uuid.uuid4().hex[:12]}"
    staging = Path(tempfile.mkdtemp(prefix="macaugov-refresh-", dir=processed))
    try:
        service_path = staging / "services.jsonl"
        crawl_registry(
            root / "data" / "sources" / "registry.json",
            raw_root / "services",
            service_path,
            max_services_per_language=args.max_services_per_language,
            request_interval=args.request_interval,
        )
        incoming = load_documents(service_path)
        if not args.skip_laws:
            law_path = staging / "laws.jsonl"
            crawl_registry(
                root / "data" / "sources" / "law_registry.json",
                raw_root / "laws",
                law_path,
                request_interval=args.request_interval,
            )
            child_path = staging / "service-children.jsonl"
            crawl_registry(
                root / "data" / "sources" / "service_children_registry.json",
                raw_root / "service-children",
                child_path,
                request_interval=args.request_interval,
            )
            incoming.extend(load_documents(law_path))
            incoming.extend(load_documents(child_path))

        previous = load_documents(target) if target.exists() else []
        previous_hashes = {document.document_id: document.content_hash for document in previous}
        merged = merge_document_versions(incoming, previous, processed / "document_versions.jsonl")
        settings = Settings.from_env(root)
        manifest = publish_corpus_atomic(
            target,
            merged,
            manifest_path=processed / "manifest.json",
            project_id=settings.project_id,
        )
        manifest["source_count"] = len(incoming)
        manifest["previous_corpus_sha256"] = (
            hashlib.sha256("\n".join(previous_hashes.values()).encode("utf-8")).hexdigest()
            if previous_hashes
            else None
        )
        manifest["changed_document_ids"] = sorted(
            document.document_id
            for document in merged
            if previous_hashes.get(document.document_id) != document.content_hash
        )
        manifest["raw_snapshot_dir"] = str(raw_root)
        manifest["error_report"] = str(raw_root / "errors.jsonl")
        (processed / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    main()
