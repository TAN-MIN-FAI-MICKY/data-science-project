"""Download pinned models and build a corpus-bound, offline vector index."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from macaugov_rag.config import Settings
from macaugov_rag.law_release import CORPUS
from macaugov_rag.local_models import MODELS, local_model_paths
from macaugov_rag.store import build_chunks, load_documents
from macaugov_rag.vector import DenseConfig, SentenceTransformerRetriever


def main() -> None:
    import torch
    from huggingface_hub import snapshot_download

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, help="Index a candidate corpus using already installed local models")
    args = parser.parse_args()
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    folder = ROOT / "data/models"
    if args.corpus:
        if not local_model_paths(ROOT):
            raise ValueError("請先安裝本機語意模型，再重新執行更新。")
        data_path = args.corpus.resolve(strict=True)
        if not data_path.is_relative_to(ROOT):
            raise ValueError("候選語料必須在專案目錄內。")
    else:
        for repository, revision in MODELS.values():
            print(f"準備本機模型：{repository} ({revision})", flush=True)
            snapshot_download(
                repository, revision=revision, local_dir=folder / repository.split("/")[-1],
                allow_patterns=["*.json", "*.txt", "model.safetensors", "sentencepiece.bpe.model", "README.md"],
            )
        data_path = Settings.from_env(ROOT).data_path
    candidate_root = data_path.parents[len(CORPUS.parts) - 1] if data_path.match(CORPUS.as_posix()) else ROOT
    documents = load_documents(data_path, project_root=candidate_root if args.corpus else ROOT)
    chunks = build_chunks([document for document in documents if document.retrieval_eligible])
    print(f"建立 {len(chunks)} 個法條片段的本機索引；只處理官方語料，不含問答。", flush=True)
    repository, revision = MODELS["embedding"]
    SentenceTransformerRetriever(chunks, DenseConfig(
        model_name=str(folder / repository.split("/")[-1]), model_revision=revision,
        local_files_only=True, cache_dir=ROOT / "data/indexes", show_progress=True,
    ))
    if args.corpus:
        print("候選語意索引已就緒。", flush=True)
        return
    ready = {role: {"repository": repository, "revision": revision}
             for role, (repository, revision) in MODELS.items()}
    temporary = folder / "ready.json.next"
    temporary.write_text(json.dumps(ready, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, folder / "ready.json")
    print("本機語意檢索已就緒。查詢時只載入本機檔案。", flush=True)


if __name__ == "__main__":
    main()
