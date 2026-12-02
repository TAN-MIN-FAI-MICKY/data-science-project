from __future__ import annotations

"""Structural lookup for legal article references.

The lexical retriever ranks chunks by term overlap, which is unreliable for a
short query such as the one asking for article one: the token also appears in
article eleven and in the table of contents, and the correct chunk may never
enter the candidate pool at all. Article references therefore bypass ranking
and are resolved against the section label produced by the article chunker.
"""

import re
from bisect import bisect_right
from typing import NamedTuple

from .models import Document, DocumentChunk, SourceLanguage
from .text import normalize_text, tokenize

_CN_DIGITS = {
    "〇": 0, "零": 0, "一": 1, "二": 2, "两": 2, "兩": 2,
    "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}

ArticleNumber = int | str
ARTICLE_REFERENCE_PATTERN = r"第\s*([0-9〇零一二两兩三四五六七八九十百千]+)(?:\s*[-－–—]?\s*([A-Za-z]))?\s*[條条]"
_ARTICLE_QUERY = re.compile(ARTICLE_REFERENCE_PATTERN)
_SECTION_LABEL = _ARTICLE_QUERY
_ARTICLE_HEADING_LINE = re.compile(
    rf"(?m)^[\"“‘「『]?(?P<section>{ARTICLE_REFERENCE_PATTERN})[\"”’」』]?\s*$"
)
_PORTUGUESE_ARTICLE_PATTERN = r"Artigo[ \t]+(?P<number>[1-9][0-9]*)\.[ºo]"
_PORTUGUESE_ARTICLE_HEADING = re.compile(rf"(?m)^(?P<section>{_PORTUGUESE_ARTICLE_PATTERN})[ \t]*$")
_STRUCTURE_HEADING = re.compile(
    r"(?m)^(?P<label>第[ \t0-9〇零一二三四五六七八九十百千]+(?P<level>[編章節]))[ \t]*$"
)
_ANNEX_HEADING = re.compile(
    r"(?m)^附(?:(?:件|表)[ \t0-9一二三四五六七八九十IVX]*(?:[：:﹕][^\n]*)?|[：:﹕][^\n]*)[ \t]*$"
)
_SIGNATURE_DATE = r"[〇零一二三四五六七八九十\d]{4}年[〇零一二三四五六七八九十\d]{1,3}月[〇零一二三四五六七八九十\d]{1,3}日"
_ENACTMENT_SIGNATURES = re.compile(
    rf"(?m)^{_SIGNATURE_DATE}[ \t]*通過[。．.]?[ \t]*\n"
    rf"[ \t]*立法會主席[^\n]*\n[ \t]*{_SIGNATURE_DATE}[ \t]*簽署[。．.]?[ \t]*\n"
    r"[ \t]*命令公[佈布][。．.]?[ \t]*\n[ \t]*行政長官[^\n]*"
)
_READER_FOOTER = re.compile(
    r"(?m)^請使用[ \t]*\n[ \t]*Adobe Reader[^\n]*\n[ \t]*或以上閱讀PDF版本檔案[。．.]?[ \t]*$"
)


class ArticleSpan(NamedTuple):
    section: str
    start: int
    end: int
    context: str | None


def _unquoted_matches(pattern: re.Pattern, text: str, *, article_pattern: str = ARTICLE_REFERENCE_PATTERN):
    """Quoted replacement provisions belong to the enclosing amending article."""
    pairs = {"“": "”", "「": "」", "『": "』", '"': '"', "«": "»"}
    # Only a quoted article heading opens a structural replacement block.
    # Ordinary definitions can contain mismatched typographic quotes in the
    # official HTML; those must not swallow the rest of the entire law.
    structural_starts = {match.start(1) for match in re.finditer(
        rf'(?m)^[ \t]*([“「『"«])[ \t\r\n]*(?={article_pattern}[ \t]*$)', text)}
    stack = []
    ranges = []
    opening = 0
    for position, character in enumerate(text):
        if stack and character == stack[-1]:
            stack.pop()
            if not stack:
                ranges.append((opening, position + 1))
        elif character in pairs and (stack or position in structural_starts):
            if not stack:
                opening = position
            stack.append(pairs[character])
    if stack:
        ranges.append((opening, len(text)))
    starts = [start for start, _ in ranges]
    for match in pattern.finditer(text):
        index = bisect_right(starts, match.start()) - 1
        if index < 0 or match.start() >= ranges[index][1]:
            yield match


def _annex_headings(text: str):
    headings = []
    first_article = next(_unquoted_matches(_ARTICLE_HEADING_LINE, text), None)
    for match in _unquoted_matches(_ANNEX_HEADING, text):
        if first_article and match.start() < first_article.start():
            continue
        preceding = text[:match.start()].rstrip()
        previous_line = preceding[preceding.rfind("\n") + 1:].strip()
        if _ARTICLE_HEADING_LINE.fullmatch(previous_line):
            continue  # e.g. 第十六條 / 附件 / 本法附件... is an article title.
        headings.append(match)
    return headings


def annex_spans(text: str) -> list[ArticleSpan]:
    """Annexes remain independently retrievable after article boundary cleanup."""
    headings = _annex_headings(text)
    end_matter = sorted(match.start() for pattern in (_ENACTMENT_SIGNATURES, _READER_FOOTER)
                        for match in _unquoted_matches(pattern, text))
    spans = []
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        boundary = bisect_right(end_matter, match.end())
        if boundary < len(end_matter):
            end = min(end, end_matter[boundary])
        spans.append(ArticleSpan(match.group(0).strip(), match.start(), end, match.group(0).strip()))
    return spans


def article_spans(text: str, *, source_language: SourceLanguage = "zh-hant") -> list[ArticleSpan]:
    """Keep chapter lineage as search context and outside verbatim article text."""
    if source_language == "pt":
        headings = list(_unquoted_matches(_PORTUGUESE_ARTICLE_HEADING, text,
                                          article_pattern=_PORTUGUESE_ARTICLE_PATTERN))
        return [ArticleSpan(heading.group("section"), heading.start(),
                            headings[index + 1].start() if index + 1 < len(headings) else len(text), None)
                for index, heading in enumerate(headings)]
    headings = list(_unquoted_matches(_ARTICLE_HEADING_LINE, text))
    structures = list(_unquoted_matches(_STRUCTURE_HEADING, text))
    boundaries = sorted([match.start() for match in structures] + [match.start() for match in _annex_headings(text)]
                        + [match.start() for pattern in (_ENACTMENT_SIGNATURES, _READER_FOOTER)
                           for match in _unquoted_matches(pattern, text)])
    structure_index = 0
    lineage: dict[int, str] = {}
    spans = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        boundary_index = bisect_right(boundaries, heading.end())
        if boundary_index < len(boundaries):
            end = min(end, boundaries[boundary_index])
        while structure_index < len(structures) and structures[structure_index].start() < heading.start():
            structure = structures[structure_index]
            structure_index += 1
            level = {"編": 0, "章": 1, "節": 2}[structure.group("level")]
            lineage = {key: value for key, value in lineage.items() if key < level}
            following = text[structure.end():].lstrip("\r\n \t")
            title = following.partition("\n")[0].strip()
            if _ARTICLE_HEADING_LINE.fullmatch(title) or _STRUCTURE_HEADING.fullmatch(title):
                title = ""
            lineage[level] = f"{structure.group('label')} {title}".strip()
        spans.append(ArticleSpan(heading.group("section"), heading.start(), end,
                                 " / ".join(lineage.values()) or None))
    return spans
_LAW_IDENTIFIER = re.compile(
    r"第\s*(\d{1,4})\s*/\s*(\d{2,4})(?:\s*/\s*M)?\s*號\s*法律",
    re.IGNORECASE,
)

# Words that carry no discriminative power when matching a law title.
_STOPWORDS = {
    "第", "條", "条", "的", "是", "甚麼", "什么", "什麼", "內容", "内容",
    "規定", "规定", "規定了", "规定了", "寫", "写", "查", "請", "请", "問", "问",
    "我想", "知", "道", "法", "法律", "條文", "条文", "意思", "如何", "怎樣", "怎样",
}
_QUESTION_FILLERS = (
    "我想知道", "請問", "请问", "請告訴我", "请告诉我", "有甚麼規定", "有什么规定",
    "規定了甚麼", "规定了什么", "內容是甚麼", "内容是什么", "有甚麼內容", "有什么内容",
    "條文內容", "条文内容", "條文", "条文", "內容", "内容", "規定", "规定", "是什麼", "是甚麼",
    "何時生效", "幾時生效", "什么时候生效", "何時", "幾時", "哪天", "何日", "何年", "何月",
    "生效", "適用", "适用", "適用日期", "适用日期", "適用時間", "适用时间", "日期", "時間",
)
# Jurisdiction is a title identity constraint, not a keyword blacklist. Only a
# place attached to the law name constrains identity; incidental locations do
# not (e.g. a person in Hong Kong asking about the Macau Basic Law).
_JURISDICTION_NAMES = {
    "macao": ("澳門特別行政區", "澳门特别行政区", "澳門", "澳门"),
    "hongkong": ("香港特別行政區", "香港特别行政区", "香港"),
    "taiwan": ("臺灣", "台灣", "台湾"),
    "china": ("中華人民共和國", "中华人民共和国", "中國", "中国"),
    "portugal": ("葡萄牙",),
    "france": ("法國", "法国"),
    "germany": ("德國", "德国"),
    "japan": ("日本",),
    "korea": ("韓國", "韩国"),
    "singapore": ("新加坡",),
    "uk": ("英國", "英国"),
    "usa": ("美國", "美国"),
    "canada": ("加拿大",),
    "australia": ("澳洲", "澳大利亞", "澳大利亚"),
}
_REGION_NAME_PARTS = tuple(sorted(
    (name for names in _JURISDICTION_NAMES.values() for name in names), key=len, reverse=True,
))


def chinese_number_to_int(value: str) -> int | None:
    """Convert a Chinese or Arabic numeral such as 21 to an int."""
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    section = 0
    number = 0
    for char in text:
        if char in _CN_DIGITS:
            number = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            unit = _CN_UNITS[char]
            section += (number or 1) * unit
            number = 0
        else:
            return None
    return section + number


def extract_article_numbers(question: str) -> list[ArticleNumber]:
    """Return the article numbers a question explicitly asks about."""
    numbers: list[ArticleNumber] = []
    for match in _ARTICLE_QUERY.finditer(question):
        number = chinese_number_to_int(match.group(1))
        if number is not None and match.group(2):
            number = f"{number}-{match.group(2).upper()}"
        if number is not None and number not in numbers:
            numbers.append(number)
    return numbers


def section_article_number(section: str | None) -> ArticleNumber | None:
    """Return the article number encoded in a chunk section label."""
    if not section:
        return None
    portuguese = _PORTUGUESE_ARTICLE_HEADING.fullmatch(section)
    if portuguese:
        return int(portuguese.group("number"))
    match = _SECTION_LABEL.search(section)
    if not match:
        return None
    number = chinese_number_to_int(match.group(1))
    return f"{number}-{match.group(2).upper()}" if number is not None and match.group(2) else number


def extract_article_text(document: Document, article_number: ArticleNumber) -> str | None:
    """Return one complete article span from a source document when structured headings exist."""
    for span in article_spans(document.text, source_language=document.language):
        if section_article_number(span.section) != article_number:
            continue
        article = document.text[span.start:span.end].strip()
        if len(article) > len(span.section) + 1:
            return article
    return None


def reviewed_article_pages(document: Document) -> dict[str, list[tuple[int, str]]]:
    """Map document-wide article spans to the reviewed text on each original page."""
    if not document.scan_review or not document.pages:
        return {}
    starts = []
    position = 0
    for page in document.pages:
        starts.append(position)
        position += len(page.text) + 2  # The reviewed transcription joins pages with two newlines.
    result = {}
    for span in article_spans(document.text, source_language=document.language):
        first = bisect_right(starts, span.start) - 1
        last = bisect_right(starts, span.end - 1) - 1
        fragments = []
        for index in range(first, last + 1):
            page = document.pages[index]
            start = starts[index]
            fragment = page.text[max(0, span.start - start):span.end - start].strip()
            if fragment:
                fragments.append((page.page, fragment))
        result[span.section] = fragments
    return result


def _discriminative_terms(question: str) -> set[str]:
    terms: set[str] = set()
    for token in tokenize(_ARTICLE_QUERY.sub(" ", question)):
        if token in _STOPWORDS or len(token) < 2:
            continue
        terms.add(token)
    return terms


def _compact_law_name(value: str, *, question: bool = False) -> str:
    value = _ARTICLE_QUERY.sub(" ", value)
    value = _LAW_IDENTIFIER.sub(" ", value)
    value = normalize_law_text(value)
    for region_name in _REGION_NAME_PARTS:
        value = value.replace(region_name, "")
    value = value.replace("公報", "").replace("法律", "")
    if question:
        for filler in _QUESTION_FILLERS:
            value = value.replace(filler, "")
        value = value.rstrip("的")
    return "".join(value.split())


def normalize_law_text(value: str) -> str:
    """Normalize punctuation and spacing without changing legal title text."""
    return "".join(normalize_text(value).split())


def _law_identifiers(value: str) -> set[str]:
    return {f"{match.group(1)}/{match.group(2)}" for match in _LAW_IDENTIFIER.finditer(value)}


def _law_jurisdiction_conflicts(question: str, title: str) -> bool:
    name = _compact_law_name(title)
    # Both a title and a registry number can carry jurisdiction. Preserve the
    # number in its own query view, including when the source has no name.
    anchors = [(normalize_law_text(_LAW_IDENTIFIER.sub("", question)), name)] if name else []
    query_ids = _law_identifiers(question)
    anchors.extend((normalize_law_text(question), normalize_law_text(match.group()))
                   for match in _LAW_IDENTIFIER.finditer(title)
                   if f"{match.group(1)}/{match.group(2)}" in query_ids)
    bridge = r"(?:的|嘅|地區|地区|現行|现行|現時|现时|目前|現在|现在)*"
    requested = {key for key, aliases in _JURISDICTION_NAMES.items() if any(
        re.search(re.escape(alias) + bridge + re.escape(anchor), query)
        for alias in aliases for query, anchor in anchors)}
    if not requested:
        return False
    source = {key for key, aliases in _JURISDICTION_NAMES.items() if any(alias in title for alias in aliases)}
    # This index is the Macau collection. Number-only local titles omit their
    # jurisdiction; the collected national laws are also queryable in Macau.
    if not source or source == {"china"}:
        source.add("macao")
    return not requested <= source


class ArticleIndex:
    """Map an article number to the chunks that carry that section label."""

    def __init__(self, chunks: list[DocumentChunk], source_documents: list[Document] | None = None) -> None:
        self._by_article: dict[ArticleNumber, list[DocumentChunk]] = {}
        self._law_titles: dict[str, str] = {}
        for chunk in chunks:
            if chunk.document_type not in {"law", "regulation"}:
                continue
            number = section_article_number(chunk.section)
            if number is None:
                continue
            self._by_article.setdefault(number, []).append(chunk)
            self._law_titles.setdefault(chunk.document_id, chunk.title)
        for document in source_documents or []:
            if document.document_id not in self._law_titles:
                continue
            identifier = _LAW_IDENTIFIER.search(document.title)
            if not identifier:
                continue
            # Only the instrument's own enactment heading establishes its name.
            # Body references to another law never grant that law's identity.
            own_heading = re.escape(identifier.group()).replace(r"\ ", r"\s*")
            republication = r"(?:本法規的內容已被\s*\n[^\n]{1,150}\n重新公[布佈]\s*\n)?"
            names = set(re.findall(rf"(?m)^{own_heading}\s*\n{republication}([^\n]{{3,150}})\n立法會根據", document.text))
            if len(names) == 1:
                name = next(iter(names)).strip()
                if normalize_law_text(name) not in normalize_law_text(document.title):
                    self._law_titles[document.document_id] = f"{document.title}《{name}》"

    def __bool__(self) -> bool:
        return bool(self._by_article)

    def article_count(self) -> int:
        return len(self._by_article)

    def example_law_title(self) -> str:
        """Return a real law title from the index, for a refusal hint.

        The previous hint suggested "第1/1999號法律第一條", a law that is not in
        this corpus, so following the advice could not work either. The example
        must also look like a law: a gazette announcement heading is indexed
        with article numbers too, but suggesting it would be absurd.
        """
        candidates: list[tuple[int, str]] = []
        seen: set[str] = set()
        for chunks in self._by_article.values():
            for chunk in chunks:
                title = chunk.title.replace("公報 - ", "").strip()
                if not title or title in seen:
                    continue
                seen.add(title)
                if "公報" in title or "PDF" in title or "公告" in title:
                    continue
                if len(title) < 4:
                    continue
                score = 0
                for marker in ("法律", "法規", "章程", "基本法", "通則", "規定"):
                    if marker in title:
                        score += 2
                ascii_letters = sum(1 for char in title if char.isascii() and char.isalpha())
                score -= ascii_letters // 4
                candidates.append((-score, title))
        candidates.sort()
        for _, title in candidates:
            return f"《{title.strip('《》')}》"
        return ""

    def is_document_reference(self, reference: str) -> bool:
        """Whether a phrase consists only of a known law name or identifier."""
        name = _compact_law_name(reference)
        ids = _law_identifiers(reference)
        if not name and not ids:
            return False
        return any(
            (not name or name == _compact_law_name(title))
            and (not ids or ids <= _law_identifiers(title))
            and not _law_jurisdiction_conflicts(reference, title)
            for title in self._law_titles.values()
        )

    def has_document_named(self, question: str) -> bool:
        """True when the question appears to name one of the indexed laws."""
        return bool(self.matching_document_ids(question))

    def reranking_question(self, question: str) -> str:
        """Once one law is identified, rank its provisions on the remaining topic.

        The original query still selects the source and retrieval candidates.
        Repeating the same law name in every query/passage pair can drown out
        the substantive topic in neural reranking. Ambiguity and title-only
        questions retain their original wording.
        """
        documents = self.matching_document_ids(question)
        if len(documents) != 1:
            return question
        title = _compact_law_name(self._law_titles[next(iter(documents))])
        if len(title) < 3:
            return question
        pattern = r"\s*".join(re.escape(character) for character in title)
        topic = re.sub(pattern, "", question, flags=re.IGNORECASE)
        substantive = _compact_law_name(topic, question=True)
        for filler in ("點樣講", "點講", "講乜嘢", "講咩", "怎麼講"):
            substantive = substantive.replace(filler, "")
        return topic if substantive else question

    def matching_document_ids(self, question: str) -> set[str]:
        """Match title phrases inside a natural question, ignoring extra wording."""
        query_name = _compact_law_name(question, question=True)
        query_ids = _law_identifiers(question)
        if query_ids:
            # A number is sufficient in a natural question. If a collected law
            # is also named, require both identities to agree. References to a
            # parent law inside an amending title are not its own registry ID.
            named_ids = {
                document_id for document_id, title in self._law_titles.items()
                if _law_name_matches(query_name, _compact_law_name(title))
            } if query_name else set()
            return {
                document_id
                for document_id, title in self._law_titles.items()
                if (own_id := _LAW_IDENTIFIER.search(title))
                and (
                    query_ids == {f"{own_id.group(1)}/{own_id.group(2)}"}
                    or (query_ids <= _law_identifiers(title)
                        and normalize_law_text(title[own_id.start():]) in normalize_law_text(question))
                )
                and not _law_jurisdiction_conflicts(question, title)
                and (not named_ids or document_id in named_ids)
            }
        if len(query_name) < 3:
            return set()
        return {
            document_id
            for document_id, title in self._law_titles.items()
            if _law_name_matches(query_name, _compact_law_name(title))
            and not _law_jurisdiction_conflicts(question, title)
        }

    def has_jurisdiction_conflict(self, question: str) -> bool:
        """Recognize a named but differently scoped law before semantic fallback."""
        query = _compact_law_name(question, question=True)
        query_ids = _law_identifiers(question)
        return any((_law_name_matches(query, _compact_law_name(title))
                    or bool(query_ids & _law_identifiers(title)))
                   and _law_jurisdiction_conflicts(question, title)
                   for title in self._law_titles.values())

    def lookup(self, question: str, numbers: list[ArticleNumber], limit: int = 20) -> list[DocumentChunk]:
        """Return chunks for the requested articles in the best-matching law.

        The law is identified from the *title* rather than the body: an
        unrelated notice that merely quotes the Basic Law must not win over the
        Basic Law itself. When the question names no identifiable law the result
        is empty, which the caller turns into an abstention instead of guessing
        which of the 145 indexed articles was meant.
        """
        matched_documents = self.matching_document_ids(question)
        if not matched_documents:
            return []
        selected = [
            chunk
            for number in numbers
            for chunk in self._by_article.get(number, [])
            if chunk.document_id in matched_documents
        ]
        selected.sort(key=lambda chunk: chunk.chunk_id)
        return selected[:limit]

    def resolve(self, question: str, limit: int = 20) -> list[DocumentChunk]:
        numbers = extract_article_numbers(question)
        if not numbers:
            return []
        return self.lookup(question, numbers, limit=limit)


def _law_name_matches(query_name: str, title_name: str) -> bool:
    """Accept a law title embedded in a longer, naturally phrased question."""
    amendment = re.match(r"修改|修訂|廢止|撤銷|增加", title_name)
    if amendment and amendment.group() not in query_name:
        return False
    return bool(title_name) and (query_name in title_name or title_name in query_name)
