from __future__ import annotations

from .text import normalize_text, tokenize

# Small, auditable domain vocabulary for cross-language service discovery.
# This is a lexical bridge for the local baseline, not a general translator.
_ALIAS_GROUPS = (
    ("澳門特區", "澳門特別行政區", "澳门特区", "澳门特别行政区"),
    ("中國", "中華人民共和國"),
    ("每週", "一星期", "每周", "一周"),
    ("週假", "每週休息日", "每週休息時間"),
    ("一天", "一日", "一個工作日", "一個工作天"),
    ("居民身份证", "居民身份證", "residents identity card", "resident identity card", "identity card", "bir"),
    ("身份证", "身份證", "identity card", "bir"),
    ("澳门特区护照", "澳門特區護照", "macao sar passport", "macao passport"),
    ("护照", "護照", "passport"),
    ("人才引进", "人才引進", "talent recruitment"),
    ("人才培养", "人才培養", "talent development"),
    ("居留许可", "居留許可", "逗留许可", "逗留許可", "residence permit", "stay permit"),
    ("交通罚款", "交通罰款", "traffic fine", "traffic fines"),
    ("旅游补贴", "旅遊補貼", "tourism subsidy"),
    ("人口統計", "人口统计", "總人口", "总人口", "人口", "total population", "population"),
    ("入境旅客", "旅客", "遊客", "游客", "visitor arrivals", "visitor", "tourist arrivals"),
    ("酒店", "住宿", "酒店入住率", "酒店入住所", "hotel", "hotels", "accommodation", "hotel occupancy"),
    ("旅客總消費", "旅客总消费", "旅客消費", "旅客消费", "total visitor spending", "visitor spending"),
    ("博彩收入", "博彩收益", "博彩毛收入", "gaming revenue", "gross gaming revenue", "casino revenue"),
    ("營收", "营收", "营业额", "營業額", "revenue", "turnover"),
    ("房價", "房价", "平均房價", "平均房价", "hotel room rate", "average room rate"),
    ("基本法", "澳门基本法", "澳門基本法", "Macao Basic Law", "Basic Law of the Macao SAR"),
)

def query_term_sets(question: str, include_aliases: bool = True) -> list[set[str]]:
    """Return the original query terms and compact, auditable translation aliases."""
    original = set(tokenize(question))
    variants = [original] if original else []
    if not include_aliases:
        return variants
    normalized = normalize_text(question)
    seen = {tuple(sorted(original))}
    for aliases in _ALIAS_GROUPS:
        if not any(normalize_text(alias) in normalized for alias in aliases):
            continue
        for alias in aliases:
            terms = set(tokenize(alias))
            key = tuple(sorted(terms))
            if terms and key not in seen:
                seen.add(key)
                variants.append(terms)
    return variants
