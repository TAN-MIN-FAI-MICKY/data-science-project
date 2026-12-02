from __future__ import annotations

import re

from .articles import annex_spans, article_spans, reviewed_article_pages
from .models import Document, DocumentChunk, DocumentPage

_SPAN_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u3400-\u9fff]")


def chunk_document(document: Document, chunk_size: int = 120, overlap: int = 20) -> list[DocumentChunk]:
    """Split a document into deterministic overlapping chunks.

    The baseline uses character spans for CJK and word spans for Latin text.
    It preserves source text exactly while keeping deterministic token windows.
    A future legal-document parser can replace this function while preserving
    the DocumentChunk contract.
    """
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap must be smaller than chunk_size")
    source_pages = document.pages or [DocumentPage(page=1, text=document.text)]
    if not any(_SPAN_TOKEN.search(page.text) for page in source_pages):
        return []
    reviewed_sections: dict[int, list[tuple[str | None, str, str | None]]] = {}
    if document.scan_review:
        for section, fragments in reviewed_article_pages(document).items():
            for page, text in fragments:
                reviewed_sections.setdefault(page, []).append((section, text, None))
    chunks: list[DocumentChunk] = []
    for source_page in source_pages:
        article_matches = [] if document.scan_review else article_spans(source_page.text, source_language=document.language)
        sections: list[tuple[str | None, str, str | None]] = []
        if document.scan_review:
            sections = reviewed_sections.get(source_page.page, [])
        elif article_matches:
            prefix = source_page.text[: article_matches[0].start].strip()
            if prefix:
                sections.append((None, prefix, None))
            for span in article_matches:
                sections.append((span.section, source_page.text[span.start:span.end].strip(), span.context))
            if document.language != "pt":
                for span in annex_spans(source_page.text):
                    sections.append((span.section, source_page.text[span.start:span.end].strip(), span.context))
        else:
            sections = [(None, source_page.text, None)]
        chunk_number = 0
        step = chunk_size - overlap
        for section, section_text, context in sections:
            spans = list(_SPAN_TOKEN.finditer(section_text))
            for token_start in range(0, len(spans), step):
                token_end = min(token_start + chunk_size, len(spans))
                window = spans[token_start:token_end]
                if not window:
                    continue
                start_char = window[0].start()
                end_char = window[-1].end()
                chunk_text = section_text[start_char:end_char].strip()
                chunk_number += 1
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{document.document_id}#page-{source_page.page}-chunk-{chunk_number}",
                        document_id=document.document_id,
                        title=document.title,
                        language=document.language,
                        department=document.department,
                        document_type=document.document_type,
                        source_url=document.source_url,
                        page=source_page.page if document.pages else None,
                        section=section,
                        section_context=context,
                        text=chunk_text,
                        token_count=len(window),
                        status=document.status,
                        status_evidence=document.status_evidence,
                        last_updated=document.last_updated,
                    )
                )
                if token_end >= len(spans):
                    break
    return chunks
