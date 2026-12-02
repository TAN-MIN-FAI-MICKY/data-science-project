from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .models import Document, DocumentPage, SourceLanguage

OcrFallback = Callable[[bytes, int], str]


def extract_pdf_pages(
    pdf_bytes: bytes,
    ocr_fallback: OcrFallback | None = None,
    min_text_chars: int = 20,
    *,
    allow_ocr_draft: bool = True,
) -> list[DocumentPage]:
    """Extract page text with PyMuPDF and invoke an optional OCR hook as needed.

    `ocr_fallback` receives the source PDF bytes and a one-based page number.
    The OCR engine stays injectable so deployments can choose PaddleOCR,
    Tesseract, or another approved runtime without changing this module.
    Callers that turn extracted text into searchable documents must reject OCR drafts.
    """
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("PDF extraction requires PyMuPDF; install the project runtime dependencies") from exc

    pages: list[DocumentPage] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        for page_index, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if len(text) < min_text_chars and ocr_fallback is not None:
                ocr_text = ocr_fallback(pdf_bytes, page_index).strip()
                if len(ocr_text) > len(text):
                    if not allow_ocr_draft:
                        raise ValueError(f"unreviewed OCR on PDF page {page_index}: keep it in the review workspace")
                    text = ocr_text
            if text:
                pages.append(DocumentPage(page=page_index, text=text))
    return pages


def document_from_pdf(
    spec: dict[str, Any],
    pdf_bytes: bytes,
    ocr_fallback: OcrFallback | None = None,
) -> Document:
    pages = extract_pdf_pages(pdf_bytes, ocr_fallback=ocr_fallback, allow_ocr_draft=False)
    if not pages:
        raise ValueError(f"PDF contains no extractable text: {spec['source_url']}")
    language: SourceLanguage = spec["language"]
    return Document(
        document_id=spec["document_id"],
        title=spec["title"],
        department=spec["department"],
        language=language,
        document_type=spec.get("document_type", "law"),
        source_url=spec["source_url"],
        file_url=spec.get("file_url", spec["source_url"]),
        published_date=spec.get("published_date"),
        effective_date=spec.get("effective_date"),
        last_updated=spec.get("last_updated"),
        version=spec.get("version"),
        status=spec.get("status", "unknown"),
        parent_document_id=spec.get("parent_document_id"),
        content_hash=hashlib.sha256(pdf_bytes).hexdigest(),
        crawl_time=datetime.now(UTC),
        pages=pages,
        text="\n\n".join(page.text for page in pages),
    )
