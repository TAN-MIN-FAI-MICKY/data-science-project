import pytest

from macaugov_rag.historical_pdf import extract_pdf_article


def test_bilingual_pdf_article_keeps_chinese_across_pages_and_excludes_other_column():
    import pymupdf

    pdf = pymupdf.open()
    first = pdf.new_page(width=600, height=800)
    first.insert_text((40, 30), "公報頁首", fontname="china-ts")
    first.insert_text((40, 100), "第五十四條\n產假期間\n一、女性僱員享有五十六日產假。", fontname="china-ts")
    first.insert_text((350, 100), "Artigo 54. Portuguese text.")
    first.insert_text((40, 790), "公報頁尾", fontname="china-ts")
    second = pdf.new_page(width=600, height=800)
    second.insert_text((40, 100), "二、僱員須提交醫生證明。\n第五十五條\n另一條內容。", fontname="china-ts")
    second.insert_text((350, 100), "Artigo 55. Other text.")
    article = extract_pdf_article(pdf.tobytes(), 54, column="left")
    assert article.source_pages == (1, 2)
    assert "女性僱員享有五十六日產假" in article.text
    assert "僱員須提交醫生證明" in article.text
    assert not any(term in article.text for term in ("Portuguese", "Artigo", "公報頁首", "公報頁尾", "第五十五條"))


def test_pdf_without_target_article_or_wrong_column_is_not_accepted():
    import pymupdf

    pdf = pymupdf.open()
    page = pdf.new_page(width=600, height=800)
    page.insert_text((40, 100), "第一條\n這是一段正式法律原文。", fontname="china-ts")
    page.insert_text((350, 100), "Artigo 1. Portuguese text only.")
    with pytest.raises(ValueError, match="article"):
        extract_pdf_article(pdf.tobytes(), 54, column="left")
    with pytest.raises(ValueError, match="Chinese"):
        extract_pdf_article(pdf.tobytes(), 1, column="right")
