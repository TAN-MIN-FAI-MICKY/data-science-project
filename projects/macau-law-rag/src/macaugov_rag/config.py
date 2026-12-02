from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_path: Path
    project_id: str = "law-gazette"
    manifest_path: Path | None = None
    supported_languages: tuple[str, ...] = ("zh-hant",)
    environment: str = "development"
    retriever: str = "hybrid"
    abstain_threshold: float = 0.6
    llm_endpoint: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    database_url: str | None = None
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    qdrant_collection: str = "macaugov_chunks"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
    reranker_model: str | None = None
    api_keys: tuple[str, ...] = ()
    cors_origins: tuple[str, ...] = ()
    trusted_proxy_ips: tuple[str, ...] = ()
    rate_limit_per_minute: int = 60
    max_question_chars: int = 2000
    require_login: bool = False
    api_url: str | None = None
    allow_local_fallback: bool = True

    @classmethod
    def from_env(cls, root: str | Path | None = None) -> Settings:
        project_root = (Path(root) if root else Path(__file__).resolve().parents[2]).resolve()
        environment = os.getenv("MACAUGOV_RAG_ENV", "development").strip().lower()
        configured_data = Path(os.getenv("MACAUGOV_RAG_DATA", "data/processed/corpus.jsonl"))
        if not configured_data.is_absolute():
            configured_data = project_root / configured_data
        configured_data = configured_data.resolve()
        try:
            configured_data.relative_to(project_root)
        except ValueError as exc:
            raise ValueError("MACAUGOV_RAG_DATA must remain inside the project directory") from exc
        fallbacks = (
            project_root / "data" / "sources" / "starter_documents.jsonl",
            project_root / "data" / "processed" / "documents.jsonl",
            project_root / "data" / "sources" / "sample_documents.jsonl",
        )
        if not configured_data.exists():
            configured_data = next((path for path in fallbacks if path.exists()), configured_data)
        threshold = float(os.getenv("MACAUGOV_RAG_ABSTAIN_THRESHOLD", "0.6"))
        if not 0 <= threshold <= 1:
            raise ValueError("MACAUGOV_RAG_ABSTAIN_THRESHOLD must be between 0 and 1")
        rate_limit = int(os.getenv("MACAUGOV_RAG_RATE_LIMIT", "60"))
        max_question_chars = int(os.getenv("MACAUGOV_RAG_MAX_QUESTION_CHARS", "2000"))
        if rate_limit < 1:
            raise ValueError("MACAUGOV_RAG_RATE_LIMIT must be a positive integer")
        if not 1 <= max_question_chars <= 4000:
            raise ValueError("MACAUGOV_RAG_MAX_QUESTION_CHARS must be between 1 and 4000")
        manifest_path = (project_root / "data" / "processed" / "manifest.json").resolve()
        configured_languages = tuple(
            value.strip() for value in os.getenv("MACAUGOV_RAG_SUPPORTED_LANGUAGES", "zh-hant").split(",") if value.strip()
        )
        if not configured_languages or any(value not in {"zh-hant", "zh-hans", "en"} for value in configured_languages):
            raise ValueError("MACAUGOV_RAG_SUPPORTED_LANGUAGES must contain only known language codes")
        return cls(
            data_path=configured_data,
            project_id=os.getenv("MACAUGOV_RAG_PROJECT_ID", "law-gazette"),
            manifest_path=manifest_path,
            supported_languages=configured_languages,
            environment=environment,
            retriever=os.getenv("MACAUGOV_RAG_RETRIEVER", "hybrid"),
            abstain_threshold=threshold,
            llm_endpoint=os.getenv("MACAUGOV_RAG_LLM_ENDPOINT"),
            llm_model=os.getenv("MACAUGOV_RAG_LLM_MODEL"),
            llm_api_key=os.getenv("MACAUGOV_RAG_LLM_API_KEY"),
            database_url=os.getenv("DATABASE_URL"),
            qdrant_url=os.getenv("MACAUGOV_RAG_QDRANT_URL"),
            qdrant_api_key=os.getenv("MACAUGOV_RAG_QDRANT_API_KEY"),
            qdrant_collection=os.getenv("MACAUGOV_RAG_QDRANT_COLLECTION", "macaugov_chunks"),
            embedding_model=os.getenv(
                "MACAUGOV_RAG_EMBEDDING_MODEL",
                "BAAI/bge-m3",
            ),
            reranker_model=os.getenv("MACAUGOV_RAG_RERANKER_MODEL"),
            api_keys=tuple(
                key.strip()
                for key in os.getenv("MACAUGOV_RAG_API_KEYS", "").split(",")
                if key.strip()
            ),
            cors_origins=tuple(
                origin.strip()
                for origin in os.getenv("MACAUGOV_RAG_CORS_ORIGINS", "").split(",")
                if origin.strip()
            ),
            trusted_proxy_ips=tuple(
                address.strip()
                for address in os.getenv("MACAUGOV_RAG_TRUSTED_PROXY_IPS", "").split(",")
                if address.strip()
            ),
            rate_limit_per_minute=rate_limit,
            max_question_chars=max_question_chars,
            require_login=os.getenv("MACAUGOV_RAG_REQUIRE_LOGIN", "false").lower() in {"1", "true", "yes"},
            api_url=os.getenv("MACAUGOV_RAG_API_URL") or None,
            allow_local_fallback=os.getenv(
                "MACAUGOV_RAG_ALLOW_LOCAL_FALLBACK",
                "false" if environment == "production" else "true",
            ).lower() in {"1", "true", "yes"},
        )
