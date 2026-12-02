import pymupdf
import pytest

from macaugov_rag.models import Document, DocumentPage, QueryRequest
from macaugov_rag.pdf import document_from_pdf, extract_pdf_pages
from macaugov_rag.retrieval import KeywordRetriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks, publish_corpus_atomic

SPEC = {
    "document_id": "portuguese-test",
    "title": "第99/1979/M號法律",
    "department": "測試資料",
    "source_url": "https://www.bo.dsaj.gov.mo/test-fixture",
}
ARTICLE_1 = (
    "Artigo 1.º\n(Primeiro provimento)\n"
    "O artigo 37.º passa a ter a seguinte redacção:\n"
    "    Art. 37.º — 1. O primeiro provimento segue as condições deste texto de teste.\n"
    "«Artigo 38.º\nOutra disposição citada no mesmo artigo.»"
)
ARTICLE_2 = "Artigo 2.º\n(Começo de vigência)\nTexto de teste sobre a publicação do diploma."


def test_explicit_portuguese_citation_keeps_original_text_and_chinese_reply(tmp_path):
    text = f"{ARTICLE_1}\n\n{ARTICLE_2}"
    document = Document(**SPEC, language="pt", document_type="law", status="unknown",
                        text=text, pages=[DocumentPage(page=1, text=text)], content_hash="a" * 64)
    chunks = build_chunks([document])
    assert {chunk.section for chunk in chunks} == {"Artigo 1.º", "Artigo 2.º"}
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[document])
    request = QueryRequest(question="請查第99/1979/M號法律第一條的公報原文。", language="zh-hant")
    answer = service.answer(request.question, language=request.language)
    assert not answer.abstained and answer.language == "zh-hant" and answer.source_language == "pt"
    citation, = answer.citations
    assert citation.language == "pt" and citation.snippet == ARTICLE_1
    assert citation.complete_article and citation.page == 1 and citation.legal_status == "unknown"
    for question in ("請查第99/1979/M號法律第三十七條的公報原文。",
                     "請查第99/1979/M號法律第三十八條的公報原文。",
                     "請查第99/1979/M號法律第一條目前生效的版本。"):
        result = service.answer(question)
        assert result.abstained and not result.citations

    target = tmp_path / "published.jsonl"
    with pytest.raises(ValueError, match="unsupported corpus language"):
        publish_corpus_atomic(target, [document])
    assert not target.exists()


def test_portuguese_heading_and_subtitle_without_body_are_not_citable():
    document = Document(**SPEC, language="pt", document_type="law", text="Artigo 1.º\n(Primeiro provimento)")
    chunks = build_chunks([document])
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[document])
    result = service.answer("請查第99/1979/M號法律第一條的公報原文。")
    assert result.abstained and not result.citations


def test_ocr_fallback_can_preview_but_never_builds_searchable_documents():
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf_bytes = pdf.tobytes()

    def fallback(_pdf_bytes, _page):
        return "第一條\n這是未覆核的辨識稿，不可投入檢索。"

    assert extract_pdf_pages(pdf_bytes, ocr_fallback=fallback)[0].text == fallback(pdf_bytes, 1)
    with pytest.raises(ValueError, match="unreviewed OCR"):
        document_from_pdf({**SPEC, "language": "zh-hant"}, pdf_bytes, ocr_fallback=fallback)


def test_native_pdf_text_is_still_ingested_when_ocr_is_not_needed():
    text = "Artigo 1.\nTexto de teste proveniente da camada textual do PDF."
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((70, 72), text)
        pdf_bytes = pdf.tobytes()

    def unexpected_ocr(_pdf_bytes, _page):
        pytest.fail("The native text layer should be sufficient")

    document = document_from_pdf({**SPEC, "language": "en"}, pdf_bytes, ocr_fallback=unexpected_ocr)
    assert document.pages[0].text == text and document.retrieval_eligible
