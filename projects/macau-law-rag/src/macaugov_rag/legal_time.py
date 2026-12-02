"""Calendar intent and explicit commencement evidence, without guessing validity."""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from .articles import chinese_number_to_int, extract_article_numbers

_DIGITS = dict(zip("〇零一二三四五六七八九", "00123456789", strict=True))
_YEAR_VALUE = r"(?:[12][0-9]{3}|[〇零一二三四五六七八九]{4})"
_PART = r"[0-9〇零一二兩三四五六七八九十百千]+"
_CJK_DATE = rf"(?P<year>{_YEAR_VALUE})\s*年\s*(?P<month>{_PART})\s*月\s*(?P<day>{_PART})\s*日"
_ISO_DATE = r"(?P<year>[12][0-9]{3})[-/.](?P<month>[0-9]{1,2})[-/.](?P<day>[0-9]{1,2})"
_MONTH = rf"(?P<year>{_YEAR_VALUE})\s*年\s*(?P<month>{_PART})\s*月"
_ISO_MONTH = r"(?<![\d/])(?P<year>[12][0-9]{3})[-/.](?P<month>[0-9]{1,2})(?![\d/.-])"
_YEAR = rf"(?P<year>{_YEAR_VALUE})\s*年"
_BARE_YEAR = r"(?<![\d/])(?P<year>[12][0-9]{3})(?![\d/])"
_RELATIVE = r"前年|去年|上年|今年|明年|後年|上個月|上月|本月|今個月|下個月|下月|前天|前日|昨天|昨日|今天|今日|明天|明日"
_COUNTED_RELATIVE = rf"(?P<count>{_PART})\s*(?:個)?(?P<unit>年|月|日|天)\s*(?P<direction>前|後)"
_HALF_YEAR = r"半年(?P<direction>前|後)"
_VAGUE_TIME = (r"以前|之前|舊版|歷史版本|當時|當年|過往|以往|往年|早年|先前|當初|舊時|修法前|修訂前|修改前|最近|近期"
               r"|(?:半|數|幾|好幾)(?:個)?(?:年|月|日|天)(?:前|後)"
               rf"|(?:{_PART}|幾|半)(?:個)?(?:星期|週|周)(?:前|後)"
               r"|(?:上|下|本|這|今|前|後)(?:個)?(?:星期|週|周)")
_LAW_NUMBER = re.compile(r"第\s*(\d{1,4}/\d{2,4}(?:/M)?)\s*號法律", re.IGNORECASE)
_EFFECT = r"(?:生效|施行|產生效力)"


@dataclass(frozen=True)
class QueryPeriod:
    start: date
    end: date
    precision: Literal["day", "month", "year"]


def _number(value: str, *, year: bool = False) -> int:
    if value.isascii() and value.isdigit():
        return int(value)
    if year and all(character in _DIGITS for character in value):
        return int("".join(_DIGITS[character] for character in value))
    number = chinese_number_to_int(value)
    if number is None:
        raise ValueError("invalid calendar date")
    return number


def _calendar_date(match, day: int | None = None) -> date:
    try:
        return date(_number(match.group("year"), year=True), _number(match.group("month")),
                    day if day is not None else _number(match.group("day")))
    except ValueError as exc:
        raise ValueError("invalid calendar date") from exc


def parse_query_period(question: str, *, today: date | None = None) -> QueryPeriod | None:
    found: list[tuple[tuple[int, int], QueryPeriod]] = []

    def overlaps(match):
        return any(match.start() < end and match.end() > start for (start, end), _ in found)

    for pattern in (_CJK_DATE, _ISO_DATE):
        for match in re.finditer(pattern, question):
            if not overlaps(match):
                day = _calendar_date(match)
                found.append((match.span(), QueryPeriod(day, day, "day")))
    for pattern in (_MONTH, _ISO_MONTH):
        for match in re.finditer(pattern, question):
            if overlaps(match):
                continue
            start = _calendar_date(match, day=1)
            end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
            found.append((match.span(), QueryPeriod(start, end, "month")))
    for pattern in (_YEAR, _BARE_YEAR):
        for match in re.finditer(pattern, question):
            if overlaps(match):
                continue
            year = _number(match.group("year"), year=True)
            found.append((match.span(), QueryPeriod(date(year, 1, 1), date(year, 12, 31), "year")))
    reference = today or date.today()
    for match in re.finditer(_HALF_YEAR, question):
        year, month = divmod(reference.year * 12 + reference.month - 1
                            + (-6 if match.group("direction") == "前" else 6), 12)
        day = date(year, month + 1, min(reference.day, calendar.monthrange(year, month + 1)[1]))
        found.append((match.span(), QueryPeriod(day, day, "day")))
    for match in re.finditer(_COUNTED_RELATIVE, question):
        if overlaps(match):
            raise ValueError("ambiguous relative calendar date")
        count = _number(match.group("count"))
        offset = count * (-1 if match.group("direction") == "前" else 1)
        unit = match.group("unit")
        if unit == "年":
            year = reference.year + offset
            period = QueryPeriod(date(year, 1, 1), date(year, 12, 31), "year")
        elif unit == "月":
            year, month = divmod(reference.year * 12 + reference.month - 1 + offset, 12)
            start = date(year, month + 1, 1)
            period = QueryPeriod(start, start.replace(day=calendar.monthrange(year, month + 1)[1]), "month")
        else:
            if not -reference.toordinal() < offset <= date.max.toordinal() - reference.toordinal():
                raise ValueError("relative calendar date is outside supported range")
            day = reference + timedelta(days=offset)
            period = QueryPeriod(day, day, "day")
        found.append((match.span(), period))
    for match in re.finditer(_RELATIVE, question):
        if overlaps(match):
            continue
        word = match.group()
        if word in {"前年", "去年", "上年", "今年", "明年", "後年"}:
            year = reference.year + {"前年": -2, "去年": -1, "上年": -1, "今年": 0, "明年": 1, "後年": 2}[word]
            period = QueryPeriod(date(year, 1, 1), date(year, 12, 31), "year")
        elif word in {"上個月", "上月", "本月", "今個月", "下個月", "下月"}:
            start = reference.replace(day=1)
            if word in {"上個月", "上月"}:
                start = (start - timedelta(days=1)).replace(day=1)
            elif word in {"下個月", "下月"}:
                start = (start.replace(day=calendar.monthrange(start.year, start.month)[1])
                         + timedelta(days=1))
            period = QueryPeriod(start, start.replace(day=calendar.monthrange(start.year, start.month)[1]), "month")
        else:
            offset = {"前天": -2, "前日": -2, "昨天": -1, "昨日": -1,
                      "今天": 0, "今日": 0, "明天": 1, "明日": 1}[word]
            day = reference + timedelta(days=offset)
            period = QueryPeriod(day, day, "day")
        found.append((match.span(), period))
    if len(found) > 1:
        raise ValueError("multiple query dates require an explicit comparison or range")
    # A criminal-procedure condition such as "判罪之前" is not a request
    # for an earlier edition. Preserve all actual dates and other past cues.
    calendar_context = re.sub(r"((?:判罪|定罪))(?:之前|以前)", r"\1前", question)
    # In a continuity question, pre-handover laws are the legal subject,
    # not a request for a pre-handover edition of the Basic Law. Only mask
    # the modifier attached to that noun; other dates/past cues remain.
    if "基本法" in question and re.search(r"保留|取消|廢除|延續", question):
        calendar_context = re.sub(r"回歸(?:以前|之前)(?:的)?澳門(?:的|原有)?(?:法律|法例)",
                                  "原有法律", calendar_context)
    if re.search(r"以前|之前|以後|之後|早於|晚於", calendar_context) and found:
        raise ValueError("calendar range needs explicit boundaries")
    if not found and re.search(_VAGUE_TIME, calendar_context):
        raise ValueError("historical intent needs an explicit calendar date")
    return found[0][1] if found else None


def temporal_search_question(question: str, *, today: date | None = None) -> str:
    """The calendar selects a version; its digits are not legal-topic evidence."""
    if parse_query_period(question, today=today) is None:
        return question
    for pattern in (_CJK_DATE, _ISO_DATE, _MONTH, _ISO_MONTH, _YEAR, _BARE_YEAR,
                    _COUNTED_RELATIVE, _HALF_YEAR, _RELATIVE):
        question = re.sub(pattern, " ", question)
    return " ".join(question.split())


def extract_commencement_rules(text: str, published_date: date | None, law_number: str | None,
                               *, scope: str = "macao_local_law") -> list[dict]:
    """Extract literal dated rules; unresolved conditions remain explicitly unresolved.

    National-law publication dates in Macau do not establish the original
    mainland promulgation date or the Macau implementation date.
    """
    rules = []
    for sentence in re.findall(r"[^。；]+[。；]?", text):
        if not re.search(_EFFECT, sentence):
            continue
        normalized = " ".join(sentence.split())
        absolute = None
        for pattern in (_CJK_DATE, _ISO_DATE):
            for match in re.finditer(pattern, normalized):
                if re.match(rf"\s*(?:起|開始)?\s*{_EFFECT}", normalized[match.end():]):
                    absolute = match
                    break
            if absolute:
                break
        relative = re.search(
            rf"(?:自|於|由)(?:公佈|公布)(?P<offset>翌日|次日|之日|當日|之翌日)(?:起)?\s*{_EFFECT}", normalized)
        general = bool(re.search(r"本(?:法律|法|條例|法規)\s*(?:自|於|由)", normalized))
        effective = _calendar_date(absolute) if absolute else None
        if relative and scope == "macao_local_law" and published_date:
            offset = 1 if "翌" in relative.group("offset") or relative.group("offset") == "次日" else 0
            effective = published_date + timedelta(days=offset)
        law_matches = list(_LAW_NUMBER.finditer(normalized))
        target = law_number
        article_numbers = None
        if not general and absolute and law_matches:
            target_match = law_matches[-1]
            target = target_match.group(1)
            article_numbers = extract_article_numbers(normalized[target_match.end():absolute.start()]) or None
        if not general and not article_numbers:
            effective = None  # e.g. an unresolved referenced clause or another instrument.
        unresolved_reason = None
        if effective and published_date and effective < published_date:
            # Could be retrospective operation or a republished parent law. The
            # sentence alone cannot distinguish those or identify its owner.
            unresolved_reason = "date precedes publication; verify retrospective effect or republished law ownership"
            effective = None
        if len(law_matches) > 1 or (law_matches and re.search(r"本法律\s*第[^。]+條", normalized[:law_matches[0].start()])):
            unresolved_reason = "multiple commencement targets require separate verified rules"
            effective = None
        kind = "general" if general else "article_override"
        if effective is None:
            kind = "unresolved_condition"
        rules.append({
            "kind": kind, "target_law_number": target, "article_numbers": article_numbers,
            "effective_from": effective.isoformat() if effective else None,
            "has_exception": kind == "unresolved_condition" or any(word in normalized for word in ("但", "不影響", "除外")),
            "scope": scope, "evidence": sentence.strip(),
            "attribution_status": "unreviewed", "unresolved_reason": unresolved_reason,
        })
    return rules
