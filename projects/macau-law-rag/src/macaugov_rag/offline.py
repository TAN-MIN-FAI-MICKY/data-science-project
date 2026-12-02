from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .article_versions import load_article_versions
from .config import Settings
from .law_release import release_access
from .local_models import MODELS, local_model_paths
from .manifest import corpus_version, load_manifest
from .models import Document
from .reranking import CrossEncoderReranker, LexicalReranker
from .retrieval import HybridRetriever, build_retriever
from .service import QaService
from .store import build_chunks, load_documents

_LOCAL_RETRIEVERS = {"keyword", "bm25", "tfidf", "hybrid"}


@dataclass(frozen=True)
class OfflineRuntime:
    settings: Settings
    data_path: Path
    documents: list[Document]
    service: QaService


def build_offline_runtime(
    project_root: str | Path,
    *,
    data_path: str | Path | None = None,
    retriever_name: str = "hybrid",
    semantic: bool | None = None,
) -> OfflineRuntime:
    """Load one local corpus and build the shared offline query service."""
    root = Path(project_root).resolve()
    with release_access(root):
        settings = Settings.from_env(root)
        source_path = Path(data_path).resolve() if data_path else settings.data_path.resolve()
        try:
            source_path.relative_to(root)
        except ValueError as exc:
            raise ValueError("local corpus must remain inside the project directory") from exc
        if retriever_name not in _LOCAL_RETRIEVERS:
            raise ValueError(f"offline retrieval supports only: {', '.join(sorted(_LOCAL_RETRIEVERS))}")

        documents = load_documents(source_path, project_root=root)
        version = corpus_version(settings.manifest_path, documents)
        binding = load_manifest(settings.manifest_path).get("article_versions")
        history = None
        if binding and binding.get("status") == "ready":
            history_path = (root / binding["path"]).resolve()
            if not history_path.is_relative_to(root):
                raise ValueError("article version bundle path escapes project")
            history = load_article_versions(history_path, root, version, expected_sha256=binding["sha256"])
    chunks = build_chunks([document for document in documents if document.retrieval_eligible])
    retriever = build_retriever(chunks, retriever_name)
    reranker = LexicalReranker()
    paths = local_model_paths(root) if semantic is not False else None
    if semantic is True and not paths:
        raise ValueError("本機語意模型未準備，請先執行 scripts/prepare_semantic.py。")
    if paths:
        from .vector import DenseConfig, SentenceTransformerRetriever

        dense = SentenceTransformerRetriever(chunks, DenseConfig(
            model_name=str(paths["embedding"]), model_revision=MODELS["embedding"][1],
            cache_dir=root / "data/indexes", local_files_only=True,
        ))
        retriever = HybridRetriever([(dense, 0.65), (retriever, 0.35)])
        reranker = CrossEncoderReranker(str(paths["reranker"]), local_files_only=True)
    service = QaService(
        retriever,
        abstain_below=settings.abstain_threshold,
        reranker=reranker,
        retrieval_method="local-semantic-hybrid" if paths else "lexical-baseline",
        project_id=settings.project_id,
        corpus_version=version,
        article_versions=history,
        unavailable_version_documents=set(binding.get("document_ids", [])) if binding else None,
        source_checked_at=max((document.crawl_time for document in documents), default=None),
        legal_content_last_changed_at=max(
            (
                document.last_updated
                for document in documents
                if document.document_type == "law" and document.last_updated is not None
            ),
            default=None,
        ),
        source_documents=documents,
        supported_languages=("zh-hant",),
        chunks=chunks,
    )
    return OfflineRuntime(settings, source_path, documents, service)
