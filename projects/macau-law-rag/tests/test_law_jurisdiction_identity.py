from __future__ import annotations

import pytest

from macaugov_rag.articles import ArticleIndex
from macaugov_rag.models import Document
from macaugov_rag.retrieval import HybridRetriever, KeywordRetriever
from macaugov_rag.service import QaService
from macaugov_rag.store import build_chunks


def document(identity: str, title: str) -> Document:
    return Document(document_id=identity, title=title, document_type="law", language="zh-hant",
                    department="測試法源", source_url="https://example.invalid/" + identity,
                    text="第一條\n本條完整測試原文。\n第二條\n另一條測試原文。")


@pytest.mark.parametrize("question", [
    "香港基本法第一條的內容是甚麼？",
    "香港特別行政區基本法第一條的內容？",
    "《中華人民共和國香港特別行政區基本法》第一條內容？",
    "香港的基本法第一條寫甚麼？",
    "香港現行嘅基本法第一條係點？",
    "香港地區基本法第一條係點？",
    "香港現時基本法第一條係點？",
    "臺灣基本法第一條的內容？",
    "法國的基本法第一條有甚麼規定？",
])
def test_explicit_other_jurisdiction_never_resolves_to_macao(question):
    docs = [document("macao", "《中華人民共和國澳門特別行政區基本法》")]
    chunks = build_chunks(docs)
    index = ArticleIndex(chunks, docs)
    assert index.matching_document_ids(question) == set()
    result = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=docs).answer(question)
    assert result.abstained and not result.citations


@pytest.mark.parametrize("question", [
    "澳門基本法第一條的內容？",
    "請問基本法第一條的內容？",
    "我在香港，想查澳門基本法第一條的內容？",
    "澳門基本法第一條是否提到香港？",
])
def test_incidental_location_does_not_override_the_named_law(question):
    docs = [document("macao", "《中華人民共和國澳門特別行政區基本法》")]
    chunks = build_chunks(docs)
    assert ArticleIndex(chunks, docs).matching_document_ids(question) == {"macao"}


def test_same_title_in_two_jurisdictions_keeps_the_requested_identity():
    docs = [document("macao", "《中華人民共和國澳門特別行政區基本法》"),
            document("hongkong", "《中華人民共和國香港特別行政區基本法》")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("澳門基本法第一條的內容？") == {"macao"}
    assert index.matching_document_ids("香港基本法第一條的內容？") == {"hongkong"}


def test_jurisdiction_check_applies_to_law_names_beyond_basic_law():
    docs = [document("labor", "第7/2008號法律《勞動關係法》")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("香港勞動關係法第一條的內容？") == set()
    assert index.matching_document_ids("澳門勞動關係法第一條的內容？") == {"labor"}


def test_foreign_named_law_without_article_does_not_fall_back_to_local_retrieval():
    docs = [document("macao", "《中華人民共和國澳門特別行政區基本法》")]
    chunks = build_chunks(docs)
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=docs)
    result = service.answer("香港基本法有甚麼規定？")
    assert result.abstained and not result.citations
    assert result.reason == "named law jurisdiction does not match collected source"


@pytest.mark.parametrize("title", ["第7/2008號法律", "第7/2008號法律《勞動關係法》"])
def test_numbered_law_keeps_its_explicit_jurisdiction(title):
    docs = [document("labor", title)]
    chunks = build_chunks(docs)
    index = ArticleIndex(chunks, docs)
    assert index.matching_document_ids("香港第7/2008號法律第一條內容？") == set()
    assert index.matching_document_ids("澳門第7/2008號法律第一條內容？") == {"labor"}


@pytest.mark.parametrize("title", ["第7/2008號法律", "第7/2008號法律《勞動關係法》"])
def test_foreign_numbered_law_without_article_does_not_use_local_source(title):
    docs = [document("labor", title)]
    chunks = build_chunks(docs)
    service = QaService(KeywordRetriever(chunks), chunks=chunks, source_documents=docs)
    result = service.answer("香港第7/2008號法律有甚麼規定？")
    assert result.abstained and not result.citations
    assert result.reason == "named law jurisdiction does not match collected source"


def test_incidental_location_and_numbered_law_keep_correct_jurisdiction():
    docs = [document("labor", "第7/2008號法律《勞動關係法》")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("我喺香港，想查澳門第7/2008號法律第一條內容？") == {"labor"}
    assert index.matching_document_ids("澳門第7/2008號法律第一條有冇提香港？") == {"labor"}


def test_number_in_amending_title_does_not_grant_parent_law_identity():
    docs = [document("parent", "第7/2008號法律《勞動關係法》"),
            document("amendment", "第23/2024號法律《修改第7/2008號法律〈勞動關係法〉》")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("第7/2008號法律第一條係點？") == {"parent"}
    assert index.matching_document_ids("第23/2024號法律第一條係點？") == {"amendment"}


def test_number_and_known_law_name_must_agree():
    docs = [document("labor", "第7/2008號法律《勞動關係法》"),
            document("consumer", "第9/2021號法律《消費者權益保護法》")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("第7/2008號法律《消費者權益保護法》第一條內容？") == set()


def test_same_number_in_two_jurisdictions_selects_only_the_requested_source():
    docs = [document("macao", "澳門第7/2008號法律"),
            document("hongkong", "香港第7/2008號法律")]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids("澳門第7/2008號法律第一條內容？") == {"macao"}
    assert index.matching_document_ids("香港第7/2008號法律第一條內容？") == {"hongkong"}


def test_complete_amending_law_title_retains_its_own_identity():
    title = "第23/2024號法律《修改第7/2008號法律〈勞動關係法〉》"
    amendment = document("amendment", title).model_copy(update={"text":
        "第23/2024號法律\n修改第7/2008號法律《勞動關係法》\n立法會根據基本法，制定本法律。\n第一條\n修改的測試原文。"})
    docs = [document("parent", "第7/2008號法律《勞動關係法》"), amendment]
    index = ArticleIndex(build_chunks(docs), docs)
    assert index.matching_document_ids(title + "第一條內容？") == {"amendment"}
    assert index.matching_document_ids("第7/2008號法律與第23/2024號法律第一條分別係點？") == set()


@pytest.mark.parametrize("question", [
    "第7/2008號法律《基本法》保護私有財產權有甚麼規定？",
    "第8888/2098號法律保護私有財產權有甚麼規定？",
])
def test_unresolved_numbered_identity_never_falls_back_to_unrelated_law(question):
    docs = [document("labor", "第7/2008號法律《勞動關係法》"),
            document("basic", "《中華人民共和國澳門特別行政區基本法》")]
    docs[0] = docs[0].model_copy(update={"text": "第一條\n本法律訂定勞動關係的一般制度。"})
    docs[1] = docs[1].model_copy(update={"text": "第六條\n澳門特別行政區以法律保護私有財產權。"})
    chunks = build_chunks(docs)
    retriever = HybridRetriever([(KeywordRetriever(chunks), 1.0)])
    service = QaService(retriever, chunks=chunks, source_documents=docs, retrieval_method="local-semantic-hybrid")
    result = service.answer(question)
    assert result.abstained and not result.citations
    assert result.reason == "explicit law identity not resolved"
