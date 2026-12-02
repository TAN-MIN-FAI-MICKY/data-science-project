from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from .article_versions import prepare_article_version_artifact
from .ingest import decode_html_snapshot, document_from_html, fetch_bytes, fetch_html
from .law_history import parse_history_links
from .manifest import corpus_sha256
from .models import Document
from .store import load_documents, publish_corpus_atomic, validate_documents

_OFFICIAL_HOSTS = {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo", "www.dsal.gov.mo", "consumer.dsedt.gov.mo"}


def _timestamped_backup(path: Path, stamp: str) -> Path:
    candidate = path.with_name(f"{path.name}.{stamp}.bak")
    suffix = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.{stamp}.{suffix}.bak")
        suffix += 1
    return candidate


def _atomic_copy(source: Path, target: Path, stamp: str, label: str) -> None:
    staged = target.with_name(f"{target.name}.{stamp}.{label}.next")
    suffix = 1
    while staged.exists():
        staged = target.with_name(f"{target.name}.{stamp}.{label}.{suffix}.next")
        suffix += 1
    shutil.copy2(source, staged)
    try:
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def _retain_reviewed_scans(downloaded, previous, pdf_fetcher, source_failure_callback, captured_at):
    official = {document.document_id: (document, raw) for _, document, raw in downloaded}
    retained = {}
    for reviewed in previous:
        review = reviewed.scan_review
        if review is None:
            continue
        phase = "scan_review_link"
        try:
            current = official.get(reviewed.document_id)
            if not current or current[0].title != reviewed.title or current[0].document_type != "law":
                raise ValueError("reviewed scan law identity changed or disappeared")
            page, raw = current
            html, _ = decode_html_snapshot(raw)
            links = parse_history_links(html, page.source_url)["pdf_links"]
            if not any(link["role"] == "original_publication" and link["url"] == review.source_url for link in links):
                raise ValueError("reviewed scan official original link changed or disappeared")
            phase = "scan_review_download"
            try:
                original = pdf_fetcher(review.source_url, timeout=45)
            except (OSError, ValueError) as exc:
                raise ValueError("reviewed scan original could not be checked") from exc
            phase = "scan_review_fingerprint"
            if hashlib.sha256(original).hexdigest() != review.source_sha256:
                raise ValueError("reviewed scan original changed; a new human review is required")
        except Exception as error:
            if source_failure_callback is not None:
                source_failure_callback({"phase": phase, "source_id": reviewed.document_id,
                                         "source_url": review.source_url, "error_type": type(error).__name__})
            raise
        retained[reviewed.document_id] = reviewed.model_copy(update={"crawl_time": captured_at})
    return retained


def refresh_project_corpus(
    project_root: str | Path,
    *,
    registry_path: str | Path | None = None,
    fetcher: Callable[..., tuple[str, bytes]] = fetch_html,
    pdf_fetcher: Callable[..., bytes] = fetch_bytes,
    progress_callback: Callable[[int, int, str], None] | None = None,
    source_failure_callback: Callable[[dict], None] | None = None,
    request_interval: float = 0.3,
    now: datetime | None = None,
) -> dict:
    """Fetch registered official pages, then publish one complete corpus version."""
    root = Path(project_root).resolve()
    registry = Path(registry_path) if registry_path else root / "data" / "sources" / "law_rag_registry.json"
    specifications = json.loads(registry.read_text(encoding="utf-8"))
    if not isinstance(specifications, list) or not specifications:
        raise ValueError("official source registry must contain at least one source")

    captured_at = now or datetime.now(UTC)
    if captured_at.tzinfo is None:
        raise ValueError("snapshot time must include a timezone")

    downloaded: list[tuple[dict, Document, bytes]] = []
    seen_ids: set[str] = set()
    for index, specification in enumerate(specifications, start=1):
        source_id = specification.get("source_id", "")
        url = specification.get("url", "")
        parsed = urlparse(url)
        if not source_id or source_id in seen_ids:
            raise ValueError(f"missing or duplicate official source id: {source_id!r}")
        if parsed.scheme != "https" or parsed.hostname not in _OFFICIAL_HOSTS:
            raise ValueError(f"source is outside the Macau official-source allowlist: {url}")
        if progress_callback:
            progress_callback(index, len(specifications), str(specification.get("title") or source_id))
        if index > 1 and request_interval > 0:
            time.sleep(request_interval)
        phase = "download"
        try:
            html, raw = fetcher(url, timeout=30)
            phase = "parse"
            document = document_from_html(specification, html, raw).model_copy(update={
                "crawl_time": captured_at,
            })
        except Exception as error:
            if source_failure_callback is not None:
                source_failure_callback({"phase": phase, "source_id": source_id, "source_url": url,
                                         "error_type": type(error).__name__})
            raise
        downloaded.append((specification, document, raw))
        seen_ids.add(source_id)

    processed = root / "data" / "processed"
    corpus_path = processed / "corpus.jsonl"
    previous = load_documents(corpus_path, project_root=root) if corpus_path.exists() else []
    retained = _retain_reviewed_scans(downloaded, previous, pdf_fetcher, source_failure_callback, captured_at)
    documents = [retained.get(document.document_id, document) for _, document, _ in downloaded]
    errors = validate_documents(documents, project_root=root)
    if errors:
        raise ValueError("official corpus validation failed: " + "; ".join(errors[:8]))

    if previous:
        previously_searchable = {
            document.document_id for document in previous
            if document.document_type == "law" and document.retrieval_eligible
        }
        lost_text = sorted(document.document_id for document in documents
                           if document.document_id in previously_searchable and not document.retrieval_eligible)
        if lost_text:
            raise ValueError(f"official corpus validation failed: previously searchable law lost its body "
                             f"({len(lost_text)}): {', '.join(lost_text[:8])}")

    stamp = captured_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    raw_parent = root / "data" / "raw"
    processed.mkdir(parents=True, exist_ok=True)
    raw_parent.mkdir(parents=True, exist_ok=True)
    raw_snapshot = raw_parent / f"law-rag-refresh-{stamp}"
    suffix = 1
    while raw_snapshot.exists():
        raw_snapshot = raw_parent / f"law-rag-refresh-{stamp}-{suffix}"
        suffix += 1
    raw_snapshot.mkdir()

    source_records: list[dict] = []
    for specification, document, raw in downloaded:
        source_id = specification["source_id"]
        scan = retained.get(source_id)
        (raw_snapshot / f"{source_id}.html").write_bytes(raw)
        source_records.append(
            {
                "source_id": source_id,
                "url": document.source_url,
                "title": document.title,
                "department": document.department,
                "published_date": document.published_date.isoformat() if document.published_date else None,
                "effective_date": document.effective_date.isoformat() if document.effective_date else None,
                "last_updated": document.last_updated.isoformat() if document.last_updated else None,
                "version": document.version,
                "status": document.status,
                "status_evidence": document.status_evidence,
                "retrieval_eligible": document.retrieval_eligible,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "snapshot_file": f"{source_id}.html",
                **({"reviewed_scan": {"source_url": scan.source_url, "source_sha256": scan.content_hash}}
                   if scan else {}),
                **{key: specification[key] for key in ("scope", "text_selection", "index_url") if key in specification},
            }
        )
    source_manifest = {
        "captured_at": captured_at.astimezone(UTC).isoformat(),
        "source_count": len(source_records),
        "sources": source_records,
    }
    (raw_snapshot / "source_manifest.json").write_text(
        json.dumps(source_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    manifest_path = processed / "manifest.json"
    corpus_backup = _timestamped_backup(corpus_path, stamp)
    manifest_backup = _timestamped_backup(manifest_path, stamp)
    history_binding = prepare_article_version_artifact(root, documents, f"sha256-{corpus_sha256(documents)[:16]}")
    manifest = publish_corpus_atomic(
        corpus_path,
        documents,
        manifest_path=manifest_path,
        backup_path=corpus_backup,
        manifest_backup_path=manifest_backup,
        project_root=root,
        manifest_metadata={
            "source_count": len(source_records),
            "source_manifest": str(raw_snapshot / "source_manifest.json"),
            "raw_snapshot_dir": str(raw_snapshot),
            "corpus_backup": str(corpus_backup),
            "manifest_backup": str(manifest_backup),
            "source_status_policy": "explicit status only from official record text; otherwise unknown",
            "retrieval_eligible_document_count": sum(document.retrieval_eligible for document in documents),
            "metadata_only_document_count": sum(not document.retrieval_eligible for document in documents),
            **({"article_versions": history_binding} if history_binding else {}),
        },
    )
    return manifest


def rollback_project_corpus(
    project_root: str | Path,
    *,
    now: datetime | None = None,
) -> dict:
    """Restore the newest matching snapshot pair while retaining both versions."""
    root = Path(project_root).resolve()
    processed = root / "data" / "processed"
    corpus_path = processed / "corpus.jsonl"
    manifest_path = processed / "manifest.json"
    captured_at = now or datetime.now(UTC)
    if captured_at.tzinfo is None:
        raise ValueError("snapshot time must include a timezone")

    backup_pairs = [
        (
            candidate,
            processed / f"manifest.json.{candidate.name[len('corpus.jsonl.'):-len('.bak')]}.bak",
        )
        for candidate in processed.glob("corpus.jsonl.*.bak")
    ]
    backup_pairs = [pair for pair in backup_pairs if pair[1].is_file()]
    if not backup_pairs:
        raise FileNotFoundError("no matching timestamped corpus and manifest backup pair found")
    corpus_backup, manifest_backup = max(backup_pairs, key=lambda pair: pair[0].name)

    previous_documents = load_documents(corpus_backup, project_root=root)
    previous_manifest = json.loads(manifest_backup.read_text(encoding="utf-8"))
    if previous_manifest.get("corpus_sha256") != corpus_sha256(previous_documents):
        raise ValueError("timestamped corpus and manifest backup do not match")
    if not corpus_path.is_file() or not manifest_path.is_file():
        raise FileNotFoundError("active corpus and manifest must exist before rollback")

    stamp = captured_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    preserved_corpus = _timestamped_backup(corpus_path, stamp)
    preserved_manifest = _timestamped_backup(manifest_path, stamp)
    shutil.copy2(corpus_path, preserved_corpus)
    shutil.copy2(manifest_path, preserved_manifest)

    try:
        _atomic_copy(corpus_backup, corpus_path, stamp, "rollback")
        _atomic_copy(manifest_backup, manifest_path, stamp, "rollback")
    except OSError:
        _atomic_copy(preserved_corpus, corpus_path, stamp, "restore")
        _atomic_copy(preserved_manifest, manifest_path, stamp, "restore")
        raise

    return {
        "operation": "rollback",
        "corpus_version": previous_manifest.get("corpus_version", "unknown"),
        "restored_corpus_backup": str(corpus_backup),
        "restored_manifest_backup": str(manifest_backup),
        "preserved_corpus_backup": str(preserved_corpus),
        "preserved_manifest_backup": str(preserved_manifest),
    }
