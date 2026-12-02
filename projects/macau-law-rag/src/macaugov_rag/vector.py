from __future__ import annotations

import hashlib
import json
import os
import time
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid5
from zipfile import BadZipFile

from .models import DocumentChunk
from .retrieval import RetrievedChunk


@dataclass(frozen=True)
class DenseConfig:
    model_name: str = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    collection: str = "macaugov_chunks"
    cache_dir: Path | None = None
    model_revision: str | None = None
    local_files_only: bool = False
    show_progress: bool = False


def embedding_text(chunk: DocumentChunk) -> str:
    return "\n".join(value for value in (chunk.section_context, chunk.text) if value)


def quiet_model_loading() -> None:
    """Model progress output is not part of the query/stdio protocol."""
    from huggingface_hub.utils import disable_progress_bars
    from transformers.utils.logging import disable_progress_bar

    disable_progress_bars()
    disable_progress_bar()


@lru_cache(maxsize=2)
def _sentence_model(model_name: str, local_files_only: bool, revision: str | None):
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError("Dense retrieval requires the semantic extra: pip install -e '.[semantic]'") from exc
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    quiet_model_loading()
    return SentenceTransformer(model_name, local_files_only=local_files_only, trust_remote_code=False)


def _read_vector_cache(path: Path):
    import numpy as np

    try:
        with np.load(path, allow_pickle=False) as archive:
            vectors = archive["vectors"]
            if vectors.ndim != 2 or not np.isfinite(vectors).all():
                return None
            return {"vectors": vectors, "key": str(archive["key"]),
                    "model_key": str(archive["model_key"]) if "model_key" in archive else None,
                    "fingerprints": archive.get("fingerprints", None)}
    except (OSError, ValueError, KeyError, EOFError, BadZipFile, zlib.error):
        return None


class SentenceTransformerRetriever:
    """Optional dense retriever; dependencies are loaded only when selected."""

    def __init__(self, chunks: list[DocumentChunk], config: DenseConfig | None = None) -> None:
        import numpy as np

        self._config = config or DenseConfig()
        self._chunks = chunks
        self._vectors = None
        identity = json.dumps({
            "model": self._config.model_name, "revision": self._config.model_revision,
            "schema": "chapter-context-v1", "chunks": [
                (chunk.chunk_id, chunk.language, embedding_text(chunk)) for chunk in chunks
            ],
        }, ensure_ascii=False, sort_keys=True).encode("utf-8")
        key = hashlib.sha256(identity).hexdigest()
        model_key = hashlib.sha256(json.dumps(
            (self._config.model_name, self._config.model_revision),
        ).encode()).hexdigest()
        fingerprints = [hashlib.sha256(embedding_text(chunk).encode("utf-8")).hexdigest() for chunk in chunks]
        cache_path = self._config.cache_dir / f"{key}.npz" if self._config.cache_dir else None
        needs_write = False
        if cache_path and cache_path.is_file():
            cache = _read_vector_cache(cache_path)
            if cache and cache["key"] == key and cache["vectors"].shape[0] == len(chunks):
                self._vectors = cache["vectors"]
                # Upgrade old exact-corpus caches while their row identity is known.
                needs_write = cache["fingerprints"] is None
        if self._vectors is None:
            pool = {}
            wanted = set(fingerprints)
            if self._config.cache_dir and self._config.cache_dir.is_dir():
                for prior_path in self._config.cache_dir.glob("*.npz"):
                    prior = _read_vector_cache(prior_path)
                    if (not prior or prior["model_key"] != model_key or prior["fingerprints"] is None
                            or len(prior["fingerprints"]) != len(prior["vectors"])):
                        continue
                    for fingerprint, vector in zip(prior["fingerprints"], prior["vectors"], strict=True):
                        if str(fingerprint) in wanted:
                            pool[str(fingerprint)] = vector.copy()
                    if wanted <= pool.keys():
                        break
            missing = {fingerprint: embedding_text(chunk) for fingerprint, chunk in zip(fingerprints, chunks, strict=True)
                       if fingerprint not in pool}
            if missing:
                encoded = self._model.encode(list(missing.values()), normalize_embeddings=True,
                                             batch_size=64, show_progress_bar=self._config.show_progress)
                pool.update(zip(missing, encoded, strict=True))
            if chunks:
                self._vectors = np.asarray([pool[fingerprint] for fingerprint in fingerprints], dtype=np.float32)
            else:
                self._vectors = np.empty((0, 0), dtype=np.float32)
            needs_write = True
        if cache_path and needs_write:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            staged_path = None
            try:
                with NamedTemporaryFile(dir=cache_path.parent, suffix=".next", delete=False) as staged:
                    staged_path = Path(staged.name)
                    np.savez_compressed(staged, vectors=self._vectors, key=np.asarray(key),
                                        fingerprints=np.asarray(fingerprints), model_key=np.asarray(model_key))
                os.replace(staged_path, cache_path)
            finally:
                if staged_path:
                    staged_path.unlink(missing_ok=True)

    @property
    def _model(self):
        return _sentence_model(self._config.model_name, self._config.local_files_only, self._config.model_revision)

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        import numpy as np

        if not self._chunks or not question.strip() or top_k < 1:
            return []
        query = self._model.encode([question], normalize_embeddings=True)[0]
        scores = np.asarray(self._vectors) @ np.asarray(query)
        ranked = np.argsort(-scores)
        results: list[RetrievedChunk] = []
        for index in ranked:
            chunk = self._chunks[int(index)]
            if language and chunk.language != language:
                continue
            results.append(RetrievedChunk(chunk=chunk, score=float(max(0.0, min(1.0, scores[index])))))
            if len(results) >= top_k:
                break
        return results


class QdrantDenseRetriever:
    """Persistent dense retriever backed by Qdrant and Sentence Transformers."""

    def __init__(self, chunks: list[DocumentChunk], config: DenseConfig) -> None:
        if not config.qdrant_url:
            raise ValueError("Qdrant retrieval requires MACAUGOV_RAG_QDRANT_URL")
        try:
            from qdrant_client import QdrantClient, models
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("Qdrant retrieval requires `pip install -e '.[semantic]'`") from exc
        self._chunks = chunks
        self._model = SentenceTransformer(config.model_name)
        self._client = QdrantClient(url=config.qdrant_url, api_key=config.qdrant_api_key)
        vector_size = self._model.get_sentence_embedding_dimension()
        manifest = "\n".join(f"{chunk.chunk_id}:{hashlib.sha256(chunk.text.encode()).hexdigest()}" for chunk in chunks)
        generation = hashlib.sha256(manifest.encode()).hexdigest()[:12]
        collection_name = f"{config.collection}_{generation}"
        self._models = models
        self._collection = collection_name
        collection_ready = False
        last_error: Exception | None = None
        for attempt in range(30):
            try:
                collection_ready = self._client.collection_exists(collection_name)
                break
            except Exception as exc:  # noqa: BLE001 - qdrant transports wrap connectivity errors by version
                last_error = exc
                time.sleep(min(2.0, 0.5 + attempt * 0.1))
        if not collection_ready and last_error is not None:
            raise RuntimeError("Qdrant endpoint is unavailable") from last_error
        if not collection_ready:
            self._client.create_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
            )
            for start in range(0, len(chunks), 64):
                batch = chunks[start : start + 64]
                vectors = self._model.encode([chunk.text for chunk in batch], normalize_embeddings=True)
                points = [
                    models.PointStruct(
                        id=str(uuid5(NAMESPACE_URL, chunk.chunk_id)),
                        vector=vector.tolist(),
                        payload=chunk.model_dump(mode="json"),
                    )
                    for chunk, vector in zip(batch, vectors, strict=True)
                ]
                self._client.upsert(collection_name=collection_name, points=points, wait=True)

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        vector = self._model.encode([question], normalize_embeddings=True)[0].tolist()
        response = self._client.query_points(
            collection_name=self._collection,
            query=vector,
            limit=max(top_k * 4, 20),
            with_payload=True,
            query_filter=(
                self._models.Filter(
                    must=[
                        self._models.FieldCondition(
                            key="language",
                            match=self._models.MatchValue(value=language),
                        )
                    ]
                )
                if language
                else None
            ),
        )
        results: list[RetrievedChunk] = []
        for point in response.points:
            chunk = DocumentChunk.model_validate(point.payload)
            if language and chunk.language != language:
                continue
            results.append(RetrievedChunk(chunk=chunk, score=max(0.0, min(1.0, float(point.score or 0.0)))))
            if len(results) >= top_k:
                break
        return results
