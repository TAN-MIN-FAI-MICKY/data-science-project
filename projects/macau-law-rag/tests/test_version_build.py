import hashlib

import pytest

from macaugov_rag import article_versions
from macaugov_rag.models import Document


def test_builds_from_full_source_and_keeps_law_effect_review_separate(tmp_path):
    document = Document(document_id="law", title="第1/2020號法律《示例法》", department="法務局",
        language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/law",
        content_hash="a" * 64, text="第一條\n完整法律條文。\n第二條\n本法律自公佈翌日起生效。")
    raw = tmp_path / "law.html"
    raw.write_bytes(b"official snapshot")
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    recipe = {"schema_version": 1, "review_method": "ai_source_review",
        "sources": {"text": {"path": "law.html", "sha256": digest, "document_id": "law",
            "document_content_hash": "a" * 64, "url": document.source_url}},
        "versions": [{"law_document_id": "law", "article_number": 1, "text_source": "text",
            "effective_from": "2020-01-02", "effective_until": None,
            "verified_through": "2026-11-16", "evidence_sources": ["text"],
            "evidence_checks": [{"source": "text", "section": 2, "contains": "公佈翌日起生效"}]}]}
    bundle = article_versions.build_article_version_bundle([document], recipe, tmp_path, "sha256-test")
    assert bundle["versions"][0]["text"] == "第一條\n完整法律條文。"
    assert bundle["review_method"] == "ai_source_review"
    assert bundle["legal_effect_review"] == "not_professionally_reviewed"
    raw.write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        article_versions.build_article_version_bundle([document], recipe, tmp_path, "sha256-test")


def test_changed_review_dependency_invalidates_its_history_without_reusing_old_bundle(tmp_path):
    import json

    raw = tmp_path / "reviewed.html"
    raw.write_bytes(b"old official bytes")
    source_dir = tmp_path / "data/sources"
    source_dir.mkdir(parents=True)
    recipe = {"schema_version": 1, "review_method": "ai_source_review",
        "sources": {"parent": {"document_id": "law", "document_content_hash": "a" * 64,
            "path": "reviewed.html", "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
            "url": "https://bo.dsaj.gov.mo/law"}}, "versions": [{"law_document_id": "law"}]}
    (source_dir / "article_version_rules.json").write_text(json.dumps(recipe), encoding="utf-8")
    document = Document(document_id="law", title="示例法", department="法務局",
        language="zh-hant", document_type="law", source_url="https://bo.dsaj.gov.mo/law",
        content_hash="b" * 64, text="第一條\n更新後的法律原文。")
    binding = article_versions.prepare_article_version_artifact(tmp_path, [document], "sha256-new")
    assert binding["status"] == "needs_review"
    assert binding["document_ids"] == ["law"]
    assert "path" not in binding
