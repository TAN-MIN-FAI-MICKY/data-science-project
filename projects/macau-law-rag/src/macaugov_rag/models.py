from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
)

Language = Literal["zh-hant", "zh-hans", "en"]
SourceLanguage = Literal[Language, "pt"]
DocumentStatus = Literal["active", "expired", "superseded", "never_effective", "unknown"]


def _public_legal_status(value: object) -> object:
    # The legacy value records an official notice, not the law's entire history.
    return "declared_ineffective" if value == "never_effective" else value


PublicLegalStatus = Annotated[
    Literal["active", "expired", "superseded", "declared_ineffective", "unknown"],
    BeforeValidator(_public_legal_status),
]


class DocumentPage(BaseModel):
    page: int = Field(ge=1)
    text: str = Field(min_length=1)


Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class ScanReviewPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    text_sha256: Sha256


class ScanReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: Literal["draft", "approved"]
    prepared_by: str
    reviewed_by: str | None = None
    reviewed_on: date | None = None
    document_id: str
    title: str
    source_url: str
    source_path: str
    source_sha256: Sha256
    pages: list[ScanReviewPage] = Field(min_length=1)


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    department: str = Field(min_length=1)
    language: SourceLanguage
    document_type: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    file_url: str | None = None
    published_date: date | None = None
    effective_date: date | None = None
    last_updated: date | None = None
    version: str | None = None
    status: DocumentStatus = "unknown"
    status_evidence: str | None = None
    retrieval_eligible: bool = True
    parent_document_id: str | None = None
    content_hash: str | None = None
    crawl_time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    pages: list[DocumentPage] = Field(default_factory=list)
    text: str = Field(min_length=1)
    scan_review: ScanReview | None = None

    @model_serializer(mode="wrap")
    def serialize_document(self, serialize):
        result = serialize(self)
        if self.scan_review is None:
            result.pop("scan_review", None)  # Preserve existing corpus fingerprints.
        return result

    @field_validator("source_url")
    @classmethod
    def source_must_be_http(cls, value: str) -> str:
        if not value.startswith(("https://", "http://")):
            raise ValueError("source_url must be an HTTP(S) URL")
        return value


class DocumentChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    document_id: str
    title: str
    language: SourceLanguage
    department: str
    document_type: str
    source_url: str
    page: int | None = None
    section: str | None = None
    section_context: str | None = None
    text: str = Field(min_length=1)
    token_count: int = Field(ge=1)
    status: DocumentStatus = "unknown"
    status_evidence: str | None = None
    last_updated: date | None = None


class Citation(BaseModel):
    document_id: str
    title: str
    department: str
    language: SourceLanguage
    source_url: str
    legal_status: PublicLegalStatus = "unknown"
    status_evidence: str | None = None
    snippet: str
    page: int | None = None
    section: str | None = None
    score: float
    complete_article: bool = False
    effective_from: date | None = None
    effective_until: date | None = None
    version_verified_through: date | None = None
    source_sha256: str | None = None
    source_pages: list[int] = Field(default_factory=list)
    version_evidence_urls: list[str] = Field(default_factory=list)
    version_applicability_notes: list[str] = Field(default_factory=list)


class SourceSummary(BaseModel):
    document_id: str
    title: str
    department: str
    language: SourceLanguage
    document_type: str
    source_url: str
    published_date: date | None = None
    effective_date: date | None = None
    last_updated: date | None = None
    version: str | None = None
    status: PublicLegalStatus
    status_evidence: str | None = None
    retrieval_eligible: bool = True


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    language: Language | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class FeedbackRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    helpful: bool
    answer: str = Field(default="", max_length=10000)
    citations: list[str] = Field(default_factory=list, max_length=20)
    comment: str | None = Field(default=None, max_length=2000)


class QueryResult(BaseModel):
    project_id: str = "law-gazette"
    corpus_version: str = "unknown"
    retrieval_method: str = "lexical-baseline"
    source_checked_at: datetime | None = None
    legal_content_last_changed_at: date | None = None
    answer: str
    language: Language
    confidence: float
    citations: list[Citation]
    abstained: bool
    reason: str | None = None
    citation_validated: bool = False
    generation_fallback: bool = False
    source_language: SourceLanguage | None = None
    query_period_start: date | None = None
    query_period_end: date | None = None
