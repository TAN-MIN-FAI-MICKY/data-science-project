from scripts.preflight import missing_configured_languages


def test_traditional_chinese_only_corpus_has_no_language_warning() -> None:
    assert missing_configured_languages({"zh-hant"}, ("zh-hant",)) == []


def test_preflight_reports_a_configured_language_missing_from_corpus() -> None:
    assert missing_configured_languages({"zh-hant"}, ("zh-hant", "en")) == ["en"]
