from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .chunking import chunk_document
from .manifest import build_manifest
from .models import Document, DocumentChunk
from .scan_reviews import verify_scan_review


def load_documents(path: str | Path, *, project_root: str | Path | None = None) -> list[Document]:
    documents: list[Document] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                document = Document.model_validate(json.loads(line))
                if document.language == "pt" or document.scan_review is not None:
                    verify_scan_review(document, project_root)
                documents.append(document)
            except Exception as exc:
                raise ValueError(f"Invalid document at {path}:{line_number}: {exc}") from exc
    return documents


def validate_documents(documents: list[Document], *, project_root: str | Path | None = None) -> list[str]:
    """Return deterministic validation errors before a corpus can be published."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    allowed_types = {"law", "law-bulletin", "regulation", "attachment", "service"}
    for document in documents:
        if document.document_id in seen_ids:
            errors.append(f"duplicate document_id: {document.document_id}")
        seen_ids.add(document.document_id)
        if document.document_type not in allowed_types:
            errors.append(f"unsupported document_type: {document.document_id}:{document.document_type}")
        if document.language == "pt" or document.scan_review is not None:
            try:
                verify_scan_review(document, project_root)
            except ValueError as exc:
                errors.append(f"{document.document_id}: {exc}")
        elif document.language != "zh-hant":
            errors.append(f"unsupported corpus language: {document.document_id}:{document.language}")
        if not document.content_hash:
            errors.append(f"missing content_hash: {document.document_id}")
        if not document.text.strip():
            errors.append(f"empty document text: {document.document_id}")
        if project_root and not document.source_url.startswith(("https://", "http://")):
            errors.append(f"invalid source_url: {document.document_id}")
    return errors


def publish_corpus_atomic(
    target: str | Path,
    documents: list[Document],
    *,
    manifest_path: str | Path | None = None,
    backup_path: str | Path | None = None,
    manifest_backup_path: str | Path | None = None,
    project_id: str = "law-gazette",
    manifest_metadata: dict | None = None,
    project_root: str | Path | None = None,
) -> dict:
    """Validate and atomically publish a corpus while retaining a rollback copy."""
    errors = validate_documents(documents, project_root=project_root)
    if errors:
        raise ValueError("corpus validation failed: " + "; ".join(errors[:8]))
    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    backup = Path(backup_path) if backup_path else target_path.with_suffix(target_path.suffix + ".bak")
    staged = target_path.with_suffix(target_path.suffix + ".next")
    payload = "\n".join(json.dumps(document.model_dump(mode="json"), ensure_ascii=False) for document in documents) + "\n"
    staged.write_text(payload, encoding="utf-8")
    had_corpus = target_path.exists()
    if had_corpus:
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target_path, backup)
    manifest = build_manifest(documents, project_id=project_id)
    if manifest_metadata:
        if set(manifest_metadata) & set(manifest):
            raise ValueError("extra metadata cannot replace corpus identity fields")
        manifest.update(manifest_metadata)
    manifest_target = Path(manifest_path) if manifest_path else None
    manifest_staged = None
    manifest_backup = None
    had_manifest = bool(manifest_target and manifest_target.exists())
    if manifest_path:
        manifest_target.parent.mkdir(parents=True, exist_ok=True)
        if had_manifest:
            manifest_backup = (
                Path(manifest_backup_path)
                if manifest_backup_path
                else manifest_target.with_suffix(manifest_target.suffix + ".bak")
            )
            manifest_backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(manifest_target, manifest_backup)
        manifest_staged = manifest_target.with_suffix(manifest_target.suffix + ".next")
        manifest_staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.replace(staged, target_path)
        if manifest_staged:
            os.replace(manifest_staged, manifest_target)
    except OSError:
        if had_corpus:
            shutil.copy2(backup, target_path)
        else:
            target_path.unlink(missing_ok=True)
        if had_manifest:
            shutil.copy2(manifest_backup, manifest_target)
        elif manifest_target:
            manifest_target.unlink(missing_ok=True)
        raise
    finally:
        staged.unlink(missing_ok=True)
        if manifest_staged:
            manifest_staged.unlink(missing_ok=True)
    return manifest


def rollback_corpus(
    target: str | Path,
    backup: str | Path | None = None,
    manifest_path: str | Path | None = None,
) -> None:
    target_path = Path(target)
    backup_path = Path(backup) if backup else target_path.with_suffix(target_path.suffix + ".bak")
    if not backup_path.exists():
        raise FileNotFoundError(f"corpus backup not found: {backup_path}")
    os.replace(backup_path, target_path)
    manifest_target = Path(manifest_path) if manifest_path else target_path.with_name("manifest.json")
    manifest_backup = manifest_target.with_suffix(manifest_target.suffix + ".bak")
    if manifest_backup.exists():
        os.replace(manifest_backup, manifest_target)


def build_chunks(documents: list[Document], chunk_size: int = 120, overlap: int = 20) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    for document in documents:
        if not document.retrieval_eligible:
            continue
        chunks.extend(chunk_document(document, chunk_size=chunk_size, overlap=overlap))
    return chunks


def merge_document_versions(
    incoming: list[Document],
    previous: list[Document] | None = None,
    history_path: str | Path | None = None,
) -> list[Document]:
    """Keep changed observation snapshots without inferring legal supersession."""
    grouped: dict[str, dict[str, Document]] = {}
    for document in [*(previous or []), *incoming]:
        key = document.content_hash or f"crawl:{document.crawl_time.isoformat()}"
        versions = grouped.setdefault(document.document_id, {})
        current = versions.get(key)
        if current is None or document.crawl_time >= current.crawl_time:
            versions[key] = document

    current_documents: list[Document] = []
    history_records: list[Document] = []
    for versions in grouped.values():
        ordered = sorted(versions.values(), key=lambda document: document.crawl_time)
        for version_number, document in enumerate(ordered[:-1], start=1):
            history_records.append(
                document.model_copy(
                    update={"version": document.version or f"snapshot-{version_number}"}
                )
            )
        latest = ordered[-1]
        latest_number = len(ordered)
        current_documents.append(
            latest.model_copy(
                update={
                    "version": latest.version or f"snapshot-{latest_number}",
                    "status": latest.status,
                }
            )
        )

    if history_path and history_records:
        path = Path(history_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        known_hashes: set[tuple[str, str | None]] = set()
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    known_hashes.add((record.get("document_id", ""), record.get("content_hash")))
        with path.open("a", encoding="utf-8") as handle:
            for document in history_records:
                key = (document.document_id, document.content_hash)
                if key not in known_hashes:
                    handle.write(json.dumps(document.model_dump(mode="json"), ensure_ascii=False) + "\n")
                    known_hashes.add(key)
    current_documents.sort(key=lambda document: (document.language, document.document_id))
    return current_documents
