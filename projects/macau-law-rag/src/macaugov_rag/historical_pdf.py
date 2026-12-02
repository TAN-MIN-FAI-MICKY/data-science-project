"""Explicit-column extraction for verified bilingual official law PDFs."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Literal

from .articles import ArticleNumber, article_spans, section_article_number


@dataclass(frozen=True)
class PdfArticle:
    text: str
    source_pages: tuple[int, ...]


def extract_pdf_article(pdf_bytes: bytes, number: ArticleNumber, *, column: Literal["left", "right"]) -> PdfArticle:
    """Keep one original article across pages, after explicit layout verification.

    This is not an automatic layout detector. A source must be inspected before
    assigning its Chinese column. Missing/duplicate headings fail closed.
    """
    import pymupdf

    if column not in {"left", "right"}:
        raise ValueError("Chinese column must be left or right")
    parts = []
    starts = []
    position = 0
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        for page in pdf:
            rectangle = page.rect
            left = 0 if column == "left" else rectangle.width / 2
            right = rectangle.width / 2 if column == "left" else rectangle.width
            clip = pymupdf.Rect(left, 50, right, rectangle.height - 25)
            text = "\n".join(line.strip() for line in page.get_text("text", clip=clip).splitlines()).strip()
            starts.append(position)
            parts.append(text)
            position += len(text) + 1
    full_text = "\n".join(parts)
    letters = sum(character.isalpha() for character in full_text)
    chinese = sum("\u3400" <= character <= "\u9fff" or 0x20000 <= ord(character) <= 0x323AF for character in full_text)
    if chinese < 10 or chinese / max(letters, 1) < 0.65:
        raise ValueError("selected PDF column is not sufficiently Chinese; verify source layout")
    matches = [span for span in article_spans(full_text) if section_article_number(span.section) == number]
    if len(matches) != 1:
        raise ValueError("expected exactly one target article in historical PDF")
    span = matches[0]
    first_page = bisect_right(starts, span.start)
    last_content_position = span.start + len(full_text[span.start:span.end].rstrip()) - 1
    last_page = bisect_right(starts, last_content_position)
    return PdfArticle(full_text[span.start:span.end].strip(), tuple(range(first_page, last_page + 1)))
