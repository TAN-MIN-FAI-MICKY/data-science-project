import pytest

from macaugov_rag.reranking import duration_heading_matches


@pytest.mark.parametrize(("question", "text", "expected"), [
    ("產假有幾多日？", "第五十四條\n產假期間\n一、女性僱員享受七十日產假。", True),
    ("僱員每年享有多少日年假？", "第四十六條\n年假權\n一、僱員有權享受不少於六個工作日的年假。", True),
    ("僱員每年享有多少日年假？", "第四十八條\n在年假期間從事活動\n僱員不得從事有報酬的活動。", False),
    ("產假有幾多日？", "第四十六條\n年假權\n僱員有權享受不少於六個工作日的年假。", False),
    ("年假可以做兼職嗎？", "第四十六條\n年假權\n僱員有權享受不少於六個工作日的年假。", False),
    ("年假有幾多日？", "第四十六條\n年假權\n僱員工作一年後取得年假權。", False),
    ("一星期有幾多日週假？", "第四十二條\n休息時間\n一、僱員在每週有權享受連續二十四小時的有薪休息時間。", True),
    ("一星期有幾多日週假？", "第三十三條\n正常工作時間\n一、正常工作時間每日不得超過八小時。", False),
])
def test_duration_evidence_requires_topic_and_length_not_incidental_period(question, text, expected):
    assert duration_heading_matches(question, text) is expected
