from __future__ import annotations

"""Regression tests for the table-of-contents guard and the refusal hint.

Both defects were observed against the shipped 158-document corpus: a question
about a real law was refused because a gazette issue's contents page outranked
it, and the refusal text advised the user to ask about a law the corpus does not
contain, so following the advice could not help either.
"""

from macaugov_rag.chunking import chunk_document
from macaugov_rag.models import Document
from macaugov_rag.retrieval import KeywordRetriever
from macaugov_rag.service import QaService

BASIC_LAW_TEXT = "第一條\n澳門特別行政區是中華人民共和國不可分離的部分。\n第二條\n澳門特別行政區享有高度自治權。"

# A gazette issue's contents page: it lists article numbers and issue structure
# but carries no article text, and it scores highest for a question that repeats
# those words.
TOC_TEXT = "目錄\n第一條\n第二條\n第一組\n第二組\n目錄索引"


def _law(title: str, text: str, document_id: str) -> Document:
    return Document(
        document_id=document_id,
        title=title,
        department="法務局",
        language="zh-hant",
        document_type="law",
        source_url=f"https://example.invalid/{document_id}",
        content_hash=(document_id * 4)[:64],
        text=text,
    )


def _service() -> QaService:
    documents = [
        _law("公報 - 第一組 目錄", TOC_TEXT, "gazette-toc"),
        _law("公報 - 中華人民共和國澳門特別行政區基本法", BASIC_LAW_TEXT, "basic-law"),
    ]
    chunks = [chunk for document in documents for chunk in chunk_document(document, chunk_size=120, overlap=20)]
    return QaService(KeywordRetriever(chunks), chunks=chunks)


def test_real_law_is_answered_even_when_a_contents_page_scores_higher() -> None:
    """The contents page must be dropped, not allowed to force a refusal."""
    result = _service().answer("澳門基本法第一條公報原文係咩？", language="zh-hant")
    assert not result.abstained
    assert "不可分離的部分" in result.answer
    assert result.citations and result.citations[0].document_id == "basic-law"


def test_contents_page_alone_still_refuses() -> None:
    documents = [_law("公報 - 第一組 目錄", TOC_TEXT, "gazette-toc")]
    chunks = [chunk for document in documents for chunk in chunk_document(document, chunk_size=120, overlap=20)]
    result = QaService(KeywordRetriever(chunks), chunks=chunks).answer(
        "公報第一組的內容是甚麼？", language="zh-hant"
    )
    assert result.abstained


def test_refusal_hint_names_a_law_that_is_actually_indexed() -> None:
    """The old hint suggested 第1/1999號法律, which this corpus does not hold."""
    service = _service()
    example = service.article_index.example_law_title()
    assert example
    assert "第1/1999號法律" not in example
    result = service.answer("第一條的內容是什麼？", language="zh-hant")
    assert result.abstained
    assert result.reason == "article reference without identifiable law"
    assert example in result.answer
