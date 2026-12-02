from datetime import date

import pytest

from macaugov_rag.article_versions import ArticleVersion, ArticleVersionIndex
from macaugov_rag.models import Document
from macaugov_rag.retrieval import KeywordRetriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks


@pytest.mark.parametrize("status,effective_date", [
    ("expired", None), ("never_effective", None), ("superseded", None),
    ("unknown", None), ("active", date(2027, 1, 1)),
])
def test_current_version_requires_positive_effect_evidence_but_text_can_still_be_read(status, effective_date):
    law = Document(document_id="test-law", title="第99/2090號法律《測試制度法》", department="測試",
                   language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/test-law",
                   text="第一條\n本法規定核對所需的程序、文件及更新責任。", status=status,
                   effective_date=effective_date)
    chunks = build_chunks([law])
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[law],
                        as_of_date=date(2026, 11, 22))
    for question in ("請查第99/2090號法律第一條目前生效的版本。", "現行《測試制度法》對核對所需的文件有甚麼規定？"):
        current = service.answer(question)
        assert current.abstained and current.reason == "current legal effect not verified"
        assert not current.citations
    original = service.answer("請查第99/2090號法律第一條的公報文字。")
    expected_status = "declared_ineffective" if status == "never_effective" else status
    assert not original.abstained and original.citations[0].legal_status == expected_status


@pytest.mark.parametrize("status,status_evidence,verified_through,expected_answer", [
    ("unknown", None, date(2026, 11, 22), False),
    ("active", None, date(2026, 11, 22), False),
    ("active", "合成效力核對證據", date(2026, 11, 21), False),
    ("active", "合成效力核對證據", date(2026, 11, 22), True),
])
def test_current_version_gate_uses_both_effect_and_text_evidence(status, status_evidence, verified_through, expected_answer):
    day = date(2026, 11, 22)
    law = Document(document_id="test-labor", title="第7/2008號法律《勞動關係法》", department="測試",
                   language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/test-labor",
                   text="第四十六條\n合成專用：私人僱員的年假日數由本測試條文規定。", status=status,
                   status_evidence=status_evidence, effective_date=date(2020, 1, 1))
    version = ArticleVersion(law_document_id=law.document_id, article_number=46, section="第四十六條",
                             text=law.text, effective_from=law.effective_date, effective_until=None,
                             verified_through=verified_through, source_url=law.source_url,
                             source_sha256="a" * 64, evidence_urls=[law.source_url])
    chunks = build_chunks([law])
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[law],
                        article_versions=ArticleVersionIndex([version]), as_of_date=day, project_id="law-gazette")
    for question in ("現行私人公司年假有幾多日？",
                     "今天生效的《勞動關係法》第四十六條版本是甚麼？",
                     "澳門私人公司做嘢，法定年假點計？",
                     "《勞動關係法》第四十六條講咩？",
                     "《勞動關係法》第四十六條公報原文係咩，同埋佢仲生效嗎？"):
        result = service.answer(question)
        assert (not result.abstained) is expected_answer
        if expected_answer:
            assert result.citations[0].legal_status == "active"
            assert result.citations[0].snippet == law.text
        else:
            assert result.reason == "current legal effect not verified"
            assert not result.citations
        if question.startswith("今天"):
            assert result.query_period_start == result.query_period_end == day
    publication = service.answer("《勞動關係法》第四十六條公報收錄咗咩原文？")
    assert not publication.abstained
    assert publication.citations[0].snippet == law.text and publication.citations[0].source_url == law.source_url
    if verified_through != day:
        assert publication.citations[0].effective_from is None
        assert publication.citations[0].version_verified_through is None
    historical = service.answer("請查 2025 年 6 月 1 日《勞動關係法》第四十六條的公報文字。")
    assert not historical.abstained and historical.citations[0].legal_status == "unknown"



@pytest.fixture
def unverified_rules_with_archive_text():
    day = date(2026, 11, 22)
    law = Document(document_id="test-law", title="第7/2008號法律《勞動關係法》", department="測試",
                   language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/test-law",
                   text="第四十六條\n合成專用：私人僱員的年假日數由本測試條文規定。", status="unknown")
    version = ArticleVersion(law_document_id=law.document_id, article_number=46, section="第四十六條",
                             text=law.text, effective_from=date(2020, 1, 1), effective_until=None,
                             verified_through=day, source_url=law.source_url,
                             source_sha256="a" * 64, evidence_urls=[law.source_url])
    chunks = build_chunks([law])
    return QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[law],
                     article_versions=ArticleVersionIndex([version]), as_of_date=day)


@pytest.mark.parametrize("question", [
    "《勞動關係法》第四十六條公報原文點寫，同埋年假有幾多日？",
    "年假可以放幾多日？請查《勞動關係法》第四十六條的公報文字。",
    "年假點計可否參考《勞動關係法》第四十六條的公報原文？",
    "《勞動關係法》第四十六條公報原文及適用規則",
    "2026 年 11 月 22 日《勞動關係法》第四十六條點計年假？",
])
def test_archival_words_cannot_bypass_current_rules_gate(unverified_rules_with_archive_text, question):
    result = unverified_rules_with_archive_text.answer(question)
    assert result.abstained
    assert result.reason == "current legal effect not verified"
    assert not result.citations


@pytest.mark.parametrize("question", [
    "《勞動關係法》第四十六條公報原文係咩？",
    "如果喺澳門想搵《勞動關係法》第四十六條，公報收錄咗咩原文？",
    "請提供第7/2008號法律第四十六條的公報文字。",
    "請提供公報所載《勞動關係法》第四十六條原文。",
])
def test_only_requested_publication_text_is_still_retrievable(unverified_rules_with_archive_text, question):
    result = unverified_rules_with_archive_text.answer(question)
    assert not result.abstained, result.reason
    assert len(result.citations) == 1
    assert result.citations[0].section == "第四十六條"
    assert result.citations[0].legal_status == "unknown"


def test_historical_date_cannot_override_separate_current_question(unverified_rules_with_archive_text):
    result = unverified_rules_with_archive_text.answer(
        "2025 年 6 月 1 日《勞動關係法》第四十六條的公報原文係咩？仲想知現行版本。"
    )
    assert result.abstained
    assert result.reason == "invalid or multiple query dates"
    assert not result.citations



def test_archive_request_can_read_two_explicit_articles_but_not_apply_them():
    law = Document(document_id="test-law", title="《測試制度法》", department="測試",
                   language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/test-law",
                   text="第一條\n本條合成測試正文。\n第二條\n本條合成測試附屬規則。", status="unknown")
    chunks = build_chunks([law])
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[law])
    archive = service.answer("請提供《測試制度法》第一條及第二條的公報原文。")
    assert not archive.abstained
    assert {c.section for c in archive.citations if c.complete_article} == {"第一條", "第二條"}
    mixed = service.answer("請提供《測試制度法》第一條及第二條的公報原文，同埋呢兩條點適用？")
    assert mixed.abstained and mixed.reason == "current legal effect not verified"
    assert not mixed.citations
