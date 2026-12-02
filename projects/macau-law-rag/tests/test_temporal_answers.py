from datetime import date

from macaugov_rag.article_versions import ArticleVersion, ArticleVersionIndex
from macaugov_rag.models import Document
from macaugov_rag.retrieval import KeywordRetriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks


def service(with_history=True):
    document = Document(document_id="labor", title="第7/2008號法律《勞動關係法》",
        department="法務局", language="zh-hant", document_type="law",
        source_url="https://bo.dsaj.gov.mo/current", status="active", status_evidence="synthetic test only", effective_date=date(2009, 1, 1),
        text="第五十四條\n產假期間\n一、女性僱員有權因分娩而享受九十日產假。\n第五十五條\n產假報酬依照本條規定。")
    chunks = build_chunks([document])
    versions = [ArticleVersion(law_document_id="labor", article_number=54,
        section="第五十四條", text=f"第五十四條\n產假期間\n一、女性僱員有權因分娩而享受{days}日產假。",
        effective_from=start, effective_until=end, verified_through=date(2026, 11, 16),
        source_url=f"https://bo.dsaj.gov.mo/{start}", source_sha256="a" * 64,
        evidence_urls=["https://bo.dsaj.gov.mo/commencement"])
        for days, start, end in [("五十六", date(2009, 1, 1), date(2020, 5, 26)),
            ("七十", date(2020, 5, 26), date(2026, 7, 28)),
            ("九十", date(2026, 7, 28), None)]]
    return QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[document],
        article_versions=ArticleVersionIndex(versions) if with_history else None,
        as_of_date=date(2026, 11, 16))


def test_explicit_date_returns_actual_old_text_and_version_source():
    result = service().answer("2019年6月1日勞動關係法第五十四條規定甚麼？")
    assert not result.abstained
    assert "五十六日" in result.answer and "九十日" not in result.answer
    citation = result.citations[0]
    assert citation.source_url.endswith("2009-01-01")
    assert citation.effective_from == date(2009, 1, 1)
    assert citation.effective_until == date(2020, 5, 26)
    assert citation.source_sha256 == "a" * 64
    assert citation.complete_article and citation.legal_status == "unknown"
    assert result.query_period_start == date(2019, 6, 1)


def test_year_crossing_change_returns_explanation_and_no_latest_quote():
    result = service().answer("2020年勞動關係法第五十四條規定甚麼？")
    assert result.abstained
    assert "多個版本" in result.answer
    assert "2020-05-26" in result.answer
    assert not result.citations


def test_missing_history_never_uses_current_article_or_unrelated_clause():
    for question in ("2010年勞動關係法第五十五條", "2010年勞動關係法的女性僱員有多少日產假？"):
        result = service(False).answer(question)
        assert result.abstained and "歷史版本" in result.answer
        assert not result.citations


def test_free_question_uses_same_date_selection_as_explicit_article():
    result = service().answer("2019年6月1日勞動關係法的女性僱員有多少日產假？")
    assert not result.abstained
    assert "五十六日" in result.answer and "九十日" not in result.answer


def test_invalid_dates_cannot_silently_select_latest():
    result = service().answer("2020年2月30日勞動關係法第五十四條")
    assert result.abstained and "日期" in result.answer


def test_undated_question_uses_current_day_and_verified_version():
    result = service().answer("勞動關係法第五十四條")
    assert not result.abstained and "九十日" in result.answer
    assert result.citations[0].effective_from == date(2026, 7, 28)


def test_invalidated_chain_blocks_latest_as_well_as_historical_answers():
    qa = service()
    qa.unavailable_version_documents = {"labor"}
    result = qa.answer("勞動關係法第五十四條")
    assert result.abstained and "重新核對" in result.answer
