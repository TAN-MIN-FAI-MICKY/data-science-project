from datetime import date

import pytest

from macaugov_rag.legal_time import extract_commencement_rules, parse_query_period


@pytest.mark.parametrize(("question", "start", "end"), [
    ("2024年12月26日，勞動關係法點講賠償？", date(2024, 12, 26), date(2024, 12, 26)),
    ("截至2024-12-27的規定", date(2024, 12, 27), date(2024, 12, 27)),
    ("二零零九年一月一日的產假規定", date(2009, 1, 1), date(2009, 1, 1)),
    ("2020年產假幾日？", date(2020, 1, 1), date(2020, 12, 31)),
    ("2020年5月的產假", date(2020, 5, 1), date(2020, 5, 31)),
])
def test_query_period_preserves_precision(question, start, end):
    period = parse_query_period(question)
    assert period.start == start
    assert period.end == end


def test_law_numbers_are_not_query_dates_and_invalid_dates_do_not_fall_back():
    assert parse_query_period("第9/2026號法律修改第7/2008號法律的內容") is None
    with pytest.raises(ValueError, match="date"):
        parse_query_period("截至2024年2月30日的規定")
    with pytest.raises(ValueError, match="multiple"):
        parse_query_period("比較2020年與2026年的規定")


def test_explicit_general_commencement_and_publication_next_day_are_distinct():
    absolute = extract_commencement_rules("第九十七條\n生效\n本法律於二零零九年一月一日生效。", date(2008, 8, 18), "7/2008")
    assert absolute[0]["effective_from"] == "2009-01-01"
    assert absolute[0]["article_numbers"] is None
    next_day = extract_commencement_rules("第二條\n生效\n本法律自公佈翌日起生效。", date(2024, 12, 26), "23/2024")
    assert next_day[0]["effective_from"] == "2024-12-27"
    assert "公佈翌日" in next_day[0]["evidence"]


def test_staged_effect_identifies_target_articles_without_the_amending_article():
    text = '''第四條
    生效及產生效力
    一、本法律自公佈翌日起生效，但不影響下款規定的適用。
    二、經第一條修改的
    第7/2008號法律
    第四十六條、第七十五條及第八十五條的規定，自二零二七年一月一日起產生效力。'''
    rules = extract_commencement_rules(text, date(2026, 7, 27), "9/2026")
    assert rules[0]["effective_from"] == "2026-07-28"
    assert rules[0]["has_exception"]
    assert rules[1]["target_law_number"] == "7/2008"
    assert rules[1]["article_numbers"] == [46, 75, 85]
    assert rules[1]["effective_from"] == "2027-01-01"


def test_unresolved_conditions_and_national_promulgation_are_not_guessed():
    text = "第八十六條\n一、本法律自二零二二年一月一日起生效。\n二、上條第一款（二）項的規定於消委會新組織法規生效後方產生效力。"
    rules = extract_commencement_rules(text, date(2021, 7, 12), "9/2021")
    assert any(rule["effective_from"] is None and rule["kind"] == "unresolved_condition" for rule in rules)
    national = extract_commencement_rules("第十八條\n本法自公佈之日起施行。", date(1999, 12, 20), None, scope="national_law_in_macao")
    assert not any(rule["effective_from"] == "1999-12-20" for rule in national)


def test_multi_target_commencement_never_silently_loses_earlier_clauses():
    text = "經本法律修改的第8/2002號法律第二條、第十三條、第十四條及在第8/2002號法律增加的第十四-A條、第十四-B條及第十四-C條，自二零二三年六月三十日起生效。"
    rules = extract_commencement_rules(text, date(2023, 5, 29), "11/2023")
    assert rules[0]["kind"] == "unresolved_condition"
    assert rules[0]["effective_from"] is None


def test_apparent_general_rule_before_publication_keeps_attribution_unresolved():
    text = "第三十五條\n本法律自二零零三年九月一日起生效。"
    rules = extract_commencement_rules(text, date(2013, 1, 7), "1/2013")
    assert rules[0]["kind"] == "unresolved_condition"
    assert rules[0]["effective_from"] is None


def test_iso_month_bare_year_and_relative_time_cannot_fall_back_to_latest():
    assert parse_query_period("2019-06勞動關係法").start == date(2019, 6, 1)
    assert parse_query_period("2019嘅產假", today=date(2026, 11, 16)).end == date(2019, 12, 31)
    assert parse_query_period("去年產假", today=date(2026, 11, 16)).start == date(2025, 1, 1)
    assert parse_query_period("上個月產假", today=date(2026, 1, 16)).start == date(2025, 12, 1)
    assert parse_query_period("昨天產假", today=date(2026, 11, 16)).start == date(2026, 11, 15)
    for question in ("以前產假", "舊版第五十四條", "2020年以前的產假"):
        with pytest.raises(ValueError):
            parse_query_period(question)


@pytest.mark.parametrize(("phrase", "start", "end"), [
    ("兩年前", date(2024, 1, 1), date(2024, 12, 31)),
    ("一年前", date(2025, 1, 1), date(2025, 12, 31)),
    ("三個月前", date(2026, 8, 1), date(2026, 8, 31)),
    ("20日前", date(2026, 10, 27), date(2026, 10, 27)),
    ("明年", date(2027, 1, 1), date(2027, 12, 31)),
    ("下個月", date(2026, 12, 1), date(2026, 12, 31)),
])
def test_counted_relative_dates_select_calendar_period(phrase, start, end):
    period = parse_query_period(f"{phrase}勞動關係法第五十四條", today=date(2026, 11, 16))
    assert period is not None
    assert (period.start, period.end) == (start, end)


@pytest.mark.parametrize("phrase", ["過往", "以往", "往年", "修法前", "早年", "幾年前", "最近", "上星期", "兩週前"])
def test_vague_time_does_not_silently_mean_today(phrase):
    with pytest.raises(ValueError):
        parse_query_period(f"{phrase}勞動關係法第五十四條")


def test_relative_date_overflow_is_a_validation_error():
    with pytest.raises(ValueError):
        parse_query_period("999999999999天前勞動關係法第五十四條")


def test_duration_units_do_not_become_historical_query_dates():
    assert parse_query_period("僱員一星期有幾多日週假？") is None
    assert parse_query_period("兩個月的試用期有甚麼規定？") is None


def test_half_year_relative_query_uses_one_calendar_day_and_clamps_month_end():
    from macaugov_rag.legal_time import temporal_search_question

    period = parse_query_period("半年前勞動關係法第五十四條", today=date(2026, 11, 16))
    assert period.start == period.end == date(2026, 5, 16)
    assert temporal_search_question("半年前勞動關係法第五十四條", today=date(2026, 11, 16)) == "勞動關係法第五十四條"
    assert parse_query_period("半年前的規定", today=date(2024, 8, 31)).start == date(2024, 2, 29)


@pytest.mark.parametrize("question", [
    "基本法點講未判罪之前應點樣對待被告？",
    "基本法在定罪之前有甚麼保障？",
    "在法院判罪以前是否應假定無罪？",
])
def test_before_conviction_is_a_legal_condition_not_a_requested_calendar_version(question):
    assert parse_query_period(question) is None


def test_legal_condition_before_does_not_turn_an_explicit_query_day_into_an_open_range():
    period = parse_query_period("2020年6月1日基本法對法院判罪之前的保障")
    assert period.start == period.end == date(2020, 6, 1)
    for question in ("判罪之前的舊版基本法", "之前勞動關係法第五十四條", "2020年以前的產假"):
        with pytest.raises(ValueError):
            parse_query_period(question)


@pytest.mark.parametrize("question", [
    "回歸以前澳門的法律是否一律取消？基本法怎樣規定？",
    "基本法有沒有保留回歸之前的澳門法律？",
    "基本法是否廢除回歸以前澳門原有法律？",
])
def test_pre_handover_laws_as_continuity_subject_do_not_request_an_old_basic_law_edition(question):
    assert parse_query_period(question) is None


def test_continuity_subject_preserves_actual_dates_and_separate_historical_intent():
    period = parse_query_period("2020年6月1日基本法有沒有保留回歸以前澳門的法律？")
    assert period.start == period.end == date(2020, 6, 1)
    for question in ("回歸以前的基本法第八條", "回歸以前澳門法律的內容", "以前基本法有沒有保留回歸以前澳門的法律？",
                     "2020年以前基本法有沒有保留回歸以前澳門的法律？"):
        with pytest.raises(ValueError):
            parse_query_period(question)
