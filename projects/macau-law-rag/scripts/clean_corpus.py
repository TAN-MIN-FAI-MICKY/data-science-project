from __future__ import annotations

"""Remove duplicated, navigational and untitled records from the law corpus.

The collector writes both a curated record (``dsaj-*``) and the raw page it
came from (``official-*``); the two share a content hash. It also keeps the
gazette home page and stores PDF attachments with the file URL as the title.
Those records lower retrieval precision for article-level questions, so they
are normalised here before the corpus is published.
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from macaugov_rag.store import load_documents, publish_corpus_atomic

_NAVIGATION_TITLES = {"主頁", "首頁", "home", "home page", "index"}
_URL_TITLE = re.compile(r"^https?://", re.IGNORECASE)
_BOILERPLATE = re.compile(r"^(?:s|　)+|(?:©|版權|版权).*$", re.MULTILINE)


def _title_from_text(text: str) -> str | None:
    """Derive a readable title from the first meaningful line of a document."""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if len(line) < 4 or len(line) > 120:
            continue
        if line.startswith(("A", "Português", "Home", ">")):
            continue
        if _URL_TITLE.match(line):
            continue
        return line
    return None


def _normalise_titles(documents):
    """Replace URL titles with a title derived from the document body."""
    changed = 0
    for document in documents:
        if not _URL_TITLE.match(document.title.strip()):
            continue
        derived = _title_from_text(document.text)
        if not derived:
            derived = document.source_url.rstrip("/").rsplit("/", 1)[-1] or document.document_id
        document.title = derived[:200]
        changed += 1
    return changed


def _dedupe(documents):
    """Keep one record per content hash, preferring curated identifiers."""

    def rank(document):
        curated = 0 if document.document_id.startswith("dsaj-") else 1
        attachment = 1 if document.document_type == "attachment" else 0
        return (curated, attachment, len(document.document_id), document.document_id)

    groups: dict[str, list] = defaultdict(list)
    for document in documents:
        key = document.content_hash or document.document_id
        groups[key].append(document)
    kept = [min(group, key=rank) for group in groups.values()]
    kept.sort(key=lambda document: document.document_id)
    return kept


def _drop_navigation(documents):
    return [document for document in documents if document.title.strip().casefold() not in _NAVIGATION_TITLES]


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean duplicated and unusable law corpus records")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    target = root / "data" / "processed" / "corpus.jsonl"
    documents = load_documents(target)
    before = len(documents)
    documents = _drop_navigation(documents)
    after_navigation = len(documents)
    retitled = _normalise_titles(documents)
    documents = _dedupe(documents)
    after_dedupe = len(documents)
    report = {
        "documents_before": before,
        "dropped_navigation": before - after_navigation,
        "retitled_from_url": retitled,
        "dropped_duplicates": after_navigation - after_dedupe,
        "documents_after": after_dedupe,
    }
    if args.dry_run:
        print(json.dumps({**report, "status": "dry_run"}, ensure_ascii=False, indent=2))
        return
    publish_corpus_atomic(target, documents, manifest_path=root / "data" / "processed" / "manifest.json")
    print(json.dumps({**report, "status": "published"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()