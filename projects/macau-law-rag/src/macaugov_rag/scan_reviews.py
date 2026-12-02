from __future__ import annotations

import hashlib
import unicodedata
from itertools import pairwise
from pathlib import Path
from urllib.parse import urlsplit

from .articles import article_spans, section_article_number
from .law_release import local_file
from .models import Document

_GAZETTE_HOSTS = {"images.bo.dsaj.gov.mo", "bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reviewer_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name).strip().casefold()


def verify_scan_review(document: Document, project_root: str | Path | None) -> None:
    """Check exact binding of the human review record; it does not authenticate the reviewer."""
    review = document.scan_review
    if review is None:
        raise ValueError("scan review required for unsupported corpus language")
    if review.review_status != "approved" or not review.reviewed_on:
        raise ValueError("scan review has no dated approval")
    preparer = _reviewer_key(review.prepared_by)
    reviewer = _reviewer_key(review.reviewed_by or "")
    if not preparer or not reviewer or preparer == reviewer:
        raise ValueError("scan review requires a separate reviewer")
    if (document.document_id, document.title, document.source_url, document.content_hash) != (
        review.document_id, review.title, review.source_url, review.source_sha256
    ):
        raise ValueError("scan review source identity does not match")
    source = urlsplit(review.source_url)
    if (source.scheme != "https" or source.netloc not in _GAZETTE_HOSTS or not source.path.lower().endswith(".pdf")
            or source.query or source.fragment or document.file_url not in (None, review.source_url)):
        raise ValueError("scan review requires an official original PDF URL")
    if (document.language != "pt" or document.document_type != "law" or not document.retrieval_eligible
            or document.status != "unknown" or document.effective_date is not None or document.status_evidence):
        raise ValueError("scan review verifies Portuguese publication text only, not legal effect")
    if document.text != "\n\n".join(page.text for page in document.pages):
        raise ValueError("scan review does not match the complete transcription")
    bindings = [(page.page, _sha256(page.text.encode("utf-8"))) for page in document.pages]
    if bindings != [(page.page, page.text_sha256) for page in review.pages]:
        raise ValueError("scan review does not match the reviewed pages or transcription")
    page_numbers = [number for number, _ in bindings]
    if page_numbers != sorted(set(page_numbers)):
        raise ValueError("scan review pages must be unique and ordered")
    if any(right != left + 1 for left, right in pairwise(page_numbers)):
        raise ValueError("scan review pages must be consecutive")
    spans = article_spans(document.text, source_language="pt")
    if not spans or spans[0].start != 0 or any(not page.text.strip() for page in document.pages):
        raise ValueError("scan review must start with an article and have no empty transcribed pages")
    articles = [section_article_number(span.section) for span in spans]
    if len(set(articles)) != len(articles):
        raise ValueError("scan review contains duplicate article numbers")
    if project_root is None:
        raise ValueError("scan review requires a project root for checking the original PDF")
    try:
        path = local_file(Path(project_root).resolve(), Path(review.source_path))
        original = path.read_bytes()
    except (OSError, ValueError) as exc:
        raise ValueError("scan review original PDF is unavailable or outside the project") from exc
    if _sha256(original) != review.source_sha256:
        raise ValueError("scan review original PDF fingerprint does not match")
    import pymupdf

    try:
        with pymupdf.open(stream=original, filetype="pdf") as pdf:
            if not pdf.is_pdf or any(number > pdf.page_count for number in page_numbers):
                raise ValueError("scan review page numbers are outside the original PDF")
    except RuntimeError as exc:
        raise ValueError("scan review original is not a readable PDF") from exc
