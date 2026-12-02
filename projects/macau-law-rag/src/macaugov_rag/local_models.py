"""Pinned local retrieval models; downloading belongs only to setup, never queries."""
from __future__ import annotations

import json
from pathlib import Path

MODELS = {
    "embedding": ("BAAI/bge-small-zh-v1.5", "7999e1d3359715c523056ef9478215996d62a620"),
    "reranker": ("BAAI/bge-reranker-base", "2cfc18c9415c912f9d8155881c133215df768a70"),
}


def local_model_paths(root: Path) -> dict[str, Path] | None:
    manifest = root / "data/models/ready.json"
    if not manifest.is_file():
        return None
    record = json.loads(manifest.read_text(encoding="utf-8"))
    paths = {}
    for role, (repository, revision) in MODELS.items():
        if record.get(role) != {"repository": repository, "revision": revision}:
            raise ValueError("本機語意模型版本不符，請重新執行 scripts/prepare_semantic.py。")
        path = root / "data/models" / repository.split("/")[-1]
        if not (path / "model.safetensors").is_file() or not (path / "config.json").is_file():
            raise ValueError("本機語意模型不完整，請重新執行 scripts/prepare_semantic.py。")
        paths[role] = path.resolve()
    return paths
