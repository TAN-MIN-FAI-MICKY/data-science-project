from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.middleware.gzip import GZipMiddleware

from .answering import OpenAICompatibleGenerator
from .config import Settings
from .database import PostgresDocumentStore
from .feedback import feedback_store_from_env
from .manifest import corpus_version
from .models import Document, FeedbackRequest, QueryRequest, QueryResult, SourceSummary
from .reranking import CrossEncoderReranker, LexicalReranker
from .retrieval import build_retriever
from .security import ApiKeyAuth, SlidingWindowRateLimiter, trusted_client_ip
from .service import QaService
from .store import build_chunks, load_documents

logger = logging.getLogger("macaugov_rag.api")
settings = Settings.from_env()
if settings.environment == "production":
    if not settings.database_url:
        raise RuntimeError("production DATABASE_URL must be configured")
    short_keys = [key for key in settings.api_keys if len(key) < 32]
    if not settings.api_keys or short_keys:
        raise RuntimeError("production API keys must be configured and contain at least 32 characters")
    if any(origin == "*" for origin in settings.cors_origins):
        raise RuntimeError("wildcard CORS origins are forbidden in production")
    if settings.rate_limit_per_minute < 1 or settings.max_question_chars > 4000:
        raise RuntimeError("production rate-limit or question-size configuration is invalid")
app = FastAPI(
    title="MacauGov-RAG API",
    version="0.3.0",
    docs_url=None if settings.environment == "production" else "/docs",
    redoc_url=None if settings.environment == "production" else "/redoc",
    openapi_url=None if settings.environment == "production" else "/openapi.json",
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
documents: list[Document] = []
service: QaService | None = None
feedback_store = None
startup_error: Exception | None = None


def _data_path() -> Path:
    return Settings.from_env().data_path


def _load_documents() -> list[Document]:
    current_settings = Settings.from_env()
    loaded = load_documents(current_settings.data_path) if current_settings.data_path.exists() else []
    if current_settings.database_url:
        store = PostgresDocumentStore(current_settings.database_url)
        if loaded:
            store.upsert(loaded)
            return loaded
        return store.load_all()
    if loaded:
        return loaded
    raise FileNotFoundError(f"Document corpus not found: {current_settings.data_path}")


def _build_service(input_documents: list[Document] | None = None) -> QaService:
    current_settings = Settings.from_env()
    loaded = _load_documents() if input_documents is None else input_documents
    generator = None
    if current_settings.llm_endpoint and current_settings.llm_model:
        generator = OpenAICompatibleGenerator(
            endpoint=current_settings.llm_endpoint,
            model=current_settings.llm_model,
            api_key=current_settings.llm_api_key,
        )
    from .vector import DenseConfig

    return QaService(
        build_retriever(
            build_chunks(loaded),
            current_settings.retriever,
            DenseConfig(
                model_name=current_settings.embedding_model,
                qdrant_url=current_settings.qdrant_url,
                qdrant_api_key=current_settings.qdrant_api_key,
                collection=current_settings.qdrant_collection,
            ),
        ),
        abstain_below=current_settings.abstain_threshold,
        generator=generator,
        reranker=(
            CrossEncoderReranker(current_settings.reranker_model)
            if current_settings.reranker_model
            else LexicalReranker()
        ),
        project_id=current_settings.project_id,
        corpus_version=corpus_version(current_settings.manifest_path, loaded),
        supported_languages=current_settings.supported_languages,
    )


try:
    documents = _load_documents()
    service = _build_service(documents)
except Exception as exc:  # keep liveness available when a dependency is down
    startup_error = exc
    logger.exception("macaugov_rag_startup_failed")

if settings.environment == "production" and startup_error is not None:
    raise RuntimeError("production startup checks failed; see the service log") from startup_error

api_auth = ApiKeyAuth(settings.api_keys)
rate_limiter = SlidingWindowRateLimiter(settings.rate_limit_per_minute)
PUBLIC_PATHS = {"/api/v1/health", "/api/v1/ready", "/docs", "/openapi.json", "/redoc"}
_request_counts: Counter[tuple[str, str, int]] = Counter()
_duration_seconds: Counter[tuple[str, str]] = Counter()
_query_outcomes: Counter[tuple[str, str]] = Counter()
_metrics_lock = Lock()

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key", "X-Request-ID"],
    )


def _require_service() -> QaService:
    if service is None:
        raise HTTPException(status_code=503, detail="service is not ready")
    return service


def _require_documents() -> list[Document]:
    if not documents:
        raise HTTPException(status_code=503, detail="document corpus is not ready")
    return documents


def _get_feedback_store():
    global feedback_store
    if feedback_store is None:
        feedback_store = feedback_store_from_env()
    return feedback_store


@app.middleware("http")
async def production_middleware(request: Request, call_next):
    requested_id = request.headers.get("X-Request-ID", "")
    request_id = requested_id if len(requested_id) <= 128 and requested_id.replace("-", "").replace("_", "").replace(".", "").isalnum() else str(uuid.uuid4())
    path = request.url.path
    protected = path.startswith("/api/v1/") and path not in PUBLIC_PATHS
    peer_ip = request.client.host if request.client else "unknown"
    client_ip = trusted_client_ip(
        peer_ip,
        request.headers.get("X-Forwarded-For"),
        settings.trusted_proxy_ips,
    )
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            too_large = int(content_length) > 1_048_576
        except ValueError:
            too_large = True
        if too_large:
            return JSONResponse(
                status_code=413,
                content={"detail": "request body too large", "request_id": request_id},
                headers={"X-Request-ID": request_id},
            )
    if protected:
        if settings.environment == "production" and not api_auth.enabled:
            return JSONResponse(
                status_code=503,
                content={"detail": "API authentication is not configured", "request_id": request_id},
                headers={"X-Request-ID": request_id},
            )
        if api_auth.enabled:
            provided = request.headers.get("X-API-Key")
            authorization = request.headers.get("Authorization", "")
            if not provided and authorization.lower().startswith("bearer "):
                provided = authorization[7:].strip()
            if not api_auth.valid(provided):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "invalid or missing API key", "request_id": request_id},
                    headers={"X-Request-ID": request_id},
                )
            rate_key = client_ip
        else:
            rate_key = client_ip
        if path != "/api/v1/metrics" and not rate_limiter.allow(rate_key):
            return JSONResponse(
                status_code=429,
                content={"detail": "rate limit exceeded", "request_id": request_id},
                headers={"X-Request-ID": request_id},
            )
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("macaugov_rag_request_failed", extra={"request_id": request_id, "path": path})
        response = JSONResponse(status_code=500, content={"detail": "internal server error", "request_id": request_id})
    response.headers["X-Request-ID"] = request_id
    route = request.scope.get("route")
    route_template = getattr(route, "path", path)
    with _metrics_lock:
        _request_counts[(request.method, route_template, response.status_code)] += 1
        _duration_seconds[(request.method, route_template)] += time.perf_counter() - started
    logger.info(
        "macaugov_rag_request",
        extra={
            "request_id": request_id,
            "path": path,
            "method": request.method,
            "status_code": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )
    return response


@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "documents": str(len(documents)),
        "retriever": settings.retriever,
        "llm_enabled": str(bool(settings.llm_endpoint and settings.llm_model)).lower(),
    }


@app.get("/api/v1/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    lines = [
        "# HELP macaugov_http_requests_total Completed HTTP requests.",
        "# TYPE macaugov_http_requests_total counter",
    ]
    with _metrics_lock:
        request_snapshot = list(_request_counts.items())
        duration_snapshot = list(_duration_seconds.items())
        query_snapshot = list(_query_outcomes.items())
    for (method, route, status), count in request_snapshot:
        lines.append(
            f'macaugov_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {count}'
        )
    lines.extend(
        [
            "# HELP macaugov_http_request_duration_seconds_sum Sum of request durations.",
            "# TYPE macaugov_http_request_duration_seconds_sum counter",
        ]
    )
    for (method, route), duration in duration_snapshot:
        lines.append(
            f'macaugov_http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {duration:.6f}'
        )
    lines.extend(
        [
            "# HELP macaugov_queries_total Query outcomes.",
            "# TYPE macaugov_queries_total counter",
        ]
    )
    for (outcome, model_mode), count in query_snapshot:
        lines.append(f'macaugov_queries_total{{outcome="{outcome}",mode="{model_mode}"}} {count}')
    return "\n".join(lines) + "\n"


@app.get("/api/v1/ready")
def ready():
    if startup_error is not None or service is None or not documents:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "documents": len(documents),
                "error": type(startup_error).__name__ if startup_error else "service unavailable",
            },
        )
    if settings.database_url:
        try:
            PostgresDocumentStore(settings.database_url, initialize_schema=False).check()
        except Exception as exc:  # noqa: BLE001 - all database driver failures must make readiness fail closed
            logger.warning("macaugov_rag_readiness_failed", extra={"dependency": "postgres", "error_type": type(exc).__name__})
            return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "postgres"})
    return {
        "status": "ready",
        "documents": len(documents),
        "retriever": settings.retriever,
        "database_configured": bool(settings.database_url),
    }


@app.post("/api/v1/query", response_model=QueryResult)
def query(request: QueryRequest) -> QueryResult:
    result = _require_service().answer(request.question, language=request.language, top_k=request.top_k)
    mode = "fallback" if result.generation_fallback else ("llm" if settings.llm_endpoint and settings.llm_model else "extractive")
    outcome = "abstained" if result.abstained else "answered"
    with _metrics_lock:
        _query_outcomes[(outcome, mode)] += 1
    return result


@app.post("/api/v1/feedback")
def feedback(request: FeedbackRequest) -> dict[str, str]:
    _get_feedback_store().append(request.model_dump(mode="json"))
    return {"status": "accepted"}


@app.get("/api/v1/sources", response_model=list[SourceSummary])
def sources(language: str | None = None) -> list[SourceSummary]:
    selected_documents = _require_documents()
    selected = selected_documents if language is None else [document for document in selected_documents if document.language == language]
    return [
        SourceSummary(
            document_id=document.document_id,
            title=document.title,
            department=document.department,
            language=document.language,
            document_type=document.document_type,
            source_url=document.source_url,
            published_date=document.published_date,
            effective_date=document.effective_date,
            last_updated=document.last_updated,
            version=document.version,
            status=document.status,
            status_evidence=document.status_evidence,
            retrieval_eligible=document.retrieval_eligible,
        )
        for document in selected
    ]


@app.get("/api/v1/documents/{document_id}", response_model=Document)
def document(document_id: str) -> Document:
    for item in _require_documents():
        if item.document_id == document_id:
            return item
    raise HTTPException(status_code=404, detail="document not found")
