from datetime import date

from macaugov_rag.article_versions import ArticleVersion, ArticleVersionIndex
from macaugov_rag.models import Document
from macaugov_rag.retrieval import KeywordRetriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks


def test_undated_current_answer_does_not_append_unversioned_scope_text():
    day = date(2026, 11, 22)
    text = "第一條\n一般規定\n本條是已核對的合成範例。"
    law = Document(document_id="fixture", title="合成範例法", department="測試",
                   language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/synthetic-test",
                   text=text + "\n第二條\n生效\n本條是未綁定現行版本的合成範例。",
                   status="active", status_evidence="只用於程式測試")
    version = ArticleVersion(law_document_id=law.document_id, article_number=1, section="第一條", text=text,
                             effective_from=date(2020, 1, 1), effective_until=None, verified_through=day,
                             source_url=law.source_url, source_sha256="a" * 64, evidence_urls=[law.source_url])
    chunks = build_chunks([law])
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=[law], as_of_date=day,
                        article_versions=ArticleVersionIndex([version]))
    result = service.answer("現行《合成範例法》第一條適用的是哪個版本？")
    assert not result.abstained, result.reason
    assert [(c.section, c.complete_article, c.snippet) for c in result.citations] == [("第一條", True, text)]