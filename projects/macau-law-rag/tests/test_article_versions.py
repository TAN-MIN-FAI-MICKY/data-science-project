from datetime import date

import pytest

from macaugov_rag.article_versions import ArticleVersion, ArticleVersionIndex
from macaugov_rag.legal_time import QueryPeriod


def version(start="2020-01-01", end="2026-01-01", text="第一條\n舊版本正式原文。"):
    return ArticleVersion(
        law_document_id="law", article_number=1, section="第一條", text=text,
        effective_from=start, effective_until=end, verified_through="2026-11-16",
        source_url="https://bo.dsaj.gov.mo/original.pdf", source_sha256="a" * 64,
        source_pages=[1, 2], evidence_urls=["https://bo.dsaj.gov.mo/amendment"],
    )


def test_intervals_are_half_open_and_years_cannot_hide_midyear_changes():
    current = version(start="2026-01-01", end=None, text="第一條\n新版本正式原文。")
    index = ArticleVersionIndex([version(), current])
    assert index.select("law", 1, QueryPeriod(date(2025, 12, 31), date(2025, 12, 31), "day")).text.startswith("第一條\n舊")
    assert index.select("law", 1, QueryPeriod(date(2026, 1, 1), date(2026, 1, 1), "day")).text.startswith("第一條\n新")
    with pytest.raises(ValueError, match="multiple|boundary"):
        index.select("law", 1, QueryPeriod(date(2025, 1, 1), date(2026, 1, 1), "year"))


def test_history_gaps_future_and_unreviewed_dates_do_not_fall_back():
    index = ArticleVersionIndex([version()])
    for day in (date(2019, 1, 1), date(2026, 2, 1), date(2027, 1, 1)):
        with pytest.raises(ValueError, match="verified|version"):
            index.select("law", 1, QueryPeriod(day, day, "day"))
    with pytest.raises(ValueError, match="version"):
        index.select("other", 1, QueryPeriod(date(2024, 1, 1), date(2024, 1, 1), "day"))


def test_overlaps_and_excerpt_placeholders_cannot_be_published():
    with pytest.raises(ValueError, match="overlap"):
        ArticleVersionIndex([version(), version(start="2025-01-01", end=None)])
    with pytest.raises(ValueError, match="complete|placeholder"):
        version(text="第一條\n一、〔……〕\n二、新內容。")


def test_open_interval_is_only_verified_until_explicit_review_horizon():
    index = ArticleVersionIndex([version(end=None)])
    day = date(2026, 11, 17)
    with pytest.raises(ValueError, match="verified"):
        index.select("law", 1, QueryPeriod(day, day, "day"))


def test_version_evidence_must_be_on_official_hosts():
    with pytest.raises(ValueError, match="official"):
        ArticleVersion.model_validate({**version().model_dump(), "source_url": "https://example.com/law"})


def test_bundle_rejects_wrong_corpus_and_changed_official_source(tmp_path):
    import hashlib
    import json

    from macaugov_rag.article_versions import load_article_versions

    raw = tmp_path / "original.pdf"
    raw.write_bytes(b"official evidence")
    bundle = {"schema_version": 1, "corpus_version": "sha256-test",
        "sources": [{"path": "original.pdf", "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
                     "url": version().source_url}],
        "versions": [{**version().model_dump(mode="json"),
                      "source_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
                      "evidence_urls": [version().source_url]}]}
    path = tmp_path / "versions.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(load_article_versions(path, tmp_path, "sha256-test", expected_sha256=expected).versions) == 1
    with pytest.raises(ValueError, match="corpus"):
        load_article_versions(path, tmp_path, "sha256-other", expected_sha256=expected)
    raw.write_bytes(b"changed evidence")
    with pytest.raises(ValueError, match="integrity"):
        load_article_versions(path, tmp_path, "sha256-test", expected_sha256=expected)


def test_bundle_modified_article_cannot_hide_behind_intact_source(tmp_path):
    import hashlib
    import json

    from macaugov_rag.article_versions import load_article_versions

    raw = tmp_path / "original.pdf"
    raw.write_bytes(b"official evidence")
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    bundle = {"schema_version": 1, "corpus_version": "sha256-test",
        "sources": [{"path": "original.pdf", "sha256": digest, "url": version().source_url}],
        "versions": [{**version().model_dump(mode="json"), "source_sha256": digest,
                      "evidence_urls": [version().source_url]}]}
    path = tmp_path / "versions.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    bundle["versions"][0]["text"] = "第一條\n偽造的一百日產假。"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        load_article_versions(path, tmp_path, "sha256-test", expected_sha256=expected)
    bundle["versions"][0]["source_sha256"] = "b" * 64
    path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="source"):
        load_article_versions(path, tmp_path, "sha256-test",
                              expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
