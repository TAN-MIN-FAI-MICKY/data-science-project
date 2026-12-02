"""Build a content-addressed version bundle and atomically bind its manifest."""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from macaugov_rag.article_versions import prepare_article_version_artifact
from macaugov_rag.manifest import corpus_sha256
from macaugov_rag.store import load_documents


def main():
    manifest_path = ROOT / "data/processed/manifest.json"
    original = manifest_path.read_bytes()
    manifest = json.loads(original)
    documents = load_documents(ROOT / "data/processed/corpus.jsonl")
    if manifest["corpus_sha256"] != corpus_sha256(documents):
        raise ValueError("corpus manifest integrity mismatch")
    binding = prepare_article_version_artifact(ROOT, documents, manifest["corpus_version"])
    if binding is None:
        raise ValueError("version review recipe is missing")
    if manifest_path.read_bytes() != original:
        raise ValueError("corpus changed while building article versions; retry")
    manifest["article_versions"] = binding
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    shutil.copy2(manifest_path, manifest_path.with_name(f"manifest.json.history-{stamp}.bak"))
    staged = manifest_path.with_suffix(".json.history-next")
    staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(staged, manifest_path)
    print(json.dumps(manifest["article_versions"], ensure_ascii=False))


if __name__ == "__main__":
    main()
