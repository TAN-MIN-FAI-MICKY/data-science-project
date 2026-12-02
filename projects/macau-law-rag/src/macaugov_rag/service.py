from __future__ import annotations

import re
from datetime import date, datetime
from itertools import pairwise

from .answering import AnswerGenerator, ExtractiveAnswerGenerator, citations_are_valid
from .article_versions import ArticleVersionIndex
from .articles import (
    ARTICLE_REFERENCE_PATTERN,
    ArticleIndex,
    extract_article_numbers,
    extract_article_text,
    reviewed_article_pages,
    section_article_number,
)
from .language import detect_language, has_question_content, refusal_language
from .legal_time import QueryPeriod, parse_query_period, temporal_search_question
from .models import Citation, Document, DocumentChunk, Language, QueryResult
from .multilingual import query_term_sets
from .reranking import Reranker, duration_heading_matches
from .retrieval import RetrievedChunk, Retriever, unique_article_results
from .text import normalize_text, tokenize

_DEFAULT_LANGUAGE: Language = "zh-hant"
_LEGAL_ADVICE_MARKERS = (
    "違法嗎", "违法吗", "是否違法", "是否违法", "我的案件", "我的個案", "我的个案",
    "會不會被判", "会不会被判", "應該告", "应该告", "起訴", "起诉", "勝訴", "胜诉",
    "法律意見", "法律意见", "律師", "律师", "is it illegal", "am i liable",
    "should i sue", "legal advice", "my case",
)
_CANTONESE_CASE_JUDGMENT = re.compile(
    r"(?:判(?:斷|下)?(?:佢|我|僱主|公司)(?:係咪|有冇)?違法|"
    r"(?:計|我會)(?:算|下|吓|我)?(?:會)?(?:攞|拎|收|有)幾多賠償)"
)
_PERSONAL_COMPENSATION_AMOUNT = re.compile(
    r"(?:我|本人)(?:的?[個个]案)?\s*"
    r"(?:[應应](?:[獲获得]|拿到)|可(?:以)?(?:拿到|[獲获]得)|能(?:拿到|[獲获]得)|[會会]拿到)"
    r"\s*(?:多少|幾多|几多)\s*(?:[賠赔][償偿]|[補补][償偿])"
)
_ARTICLE_RANGE = re.compile(rf"{ARTICLE_REFERENCE_PATTERN}\s*(?:至|到|[-~～－–—])\s*{ARTICLE_REFERENCE_PATTERN}")

_CURRENT_EFFECT_QUERY = re.compile(
    r"現行|(?:目前|現在|當前|現時|現已|至今|仍然?|仲|依家|而家|今[天日])[^，。！？；]{0,8}"
    r"(?:生效|有效|適用(?:的)?版本)|currently in force|current(?:ly)? effective",
    re.IGNORECASE,
)

# Parse a standalone archive request instead of lifting the current-version
# requirement whenever a larger question mentions the Gazette.
_SOURCE_REQUEST_START = re.compile(
    r"^(?:\$macau-law\s+)?(?:(?:如果喺澳門想搵|我想(?:查閱|查|看|讀|找|搵)|"
    r"(?:麻煩|請)?(?:幫我)?(?:提供|列出|查閱|查|引用|讀|找|搵))\s*)?"
)
_SOURCE_TEXT_LABEL = r"(?:完整\s*)?(?:原文|正文|文字|文本)"
_SOURCE_REQUEST_END = r"(?:係咩|是甚麼|是什麼|點寫|寫咩)?[。！!？?]*"
_SOURCE_AFTER_ARTICLE = re.compile(
    rf"(?:的|嘅)?\s*[,，]?\s*公報(?:所載|刊載|收錄(?:咗)?|發布)?"
    rf"(?:的|嘅)?(?:咩|甚麼|什麼)?{_SOURCE_TEXT_LABEL}{_SOURCE_REQUEST_END}"
)
_SOURCE_ARTICLE_JOIN = re.compile(r"\s*(?:、|[,，]|及|和|與|同)\s*")
_SOURCE_BEFORE_LAW = re.compile(r"^公報(?:所載|刊載|收錄(?:咗)?|發布)(?:的|嘅)?\s*")
_SOURCE_AFTER_LEADING_GAZETTE = re.compile(rf"(?:的|嘅)?{_SOURCE_TEXT_LABEL}{_SOURCE_REQUEST_END}")


def _is_publication_text_only(question: str, index: ArticleIndex) -> bool:
    text = _SOURCE_REQUEST_START.sub("", question.strip(), count=1)
    refs = list(re.finditer(ARTICLE_REFERENCE_PATTERN, text))
    if not refs or any(not _SOURCE_ARTICLE_JOIN.fullmatch(text[left.end():right.start()])
                       for left, right in pairwise(refs)):
        return False
    law = text[:refs[0].start()].strip()
    tail = text[refs[-1].end():].strip()
    if _SOURCE_AFTER_ARTICLE.fullmatch(tail):
        return index.is_document_reference(law)
    gazette = _SOURCE_BEFORE_LAW.match(law)
    return (gazette is not None and bool(_SOURCE_AFTER_LEADING_GAZETTE.fullmatch(tail))
            and index.is_document_reference(law[gazette.end():].strip()))

# A question that asks for several articles cannot be answered by returning
# one. The previous build answered "which articles cover residents' rights"
# with article 11 at confidence 1.0, which is a wrong answer stated with full
# certainty. Those questions are refused until the system can enumerate.
_ENUMERATION_MARKERS = (
    "有哪些", "哪些", "有甚麼條文", "有什么条文", "條文有哪些", "条文有哪些",
    "列出", "全部條文", "所有條文", "全文", "目錄", "目录",
    "which articles", "list all", "all articles", "table of contents",
)

# Gazette issues are published as a table-of-contents page whose body is the
# navigation chrome of the printed PDF. Quoting it answers nothing.
_TOC_PDF_MARKER = "全文版本pdf"
_TOC_HEADING_MARKERS = ("目 錄", "目錄", "目 录")


def _enumeration_refusal(language: Language) -> str:
    if language == "en":
        return (
            "This question asks for several articles. This release answers one specified article at a time; "
            "please name the article, for example \"Article 21\"."
        )
    if language == "zh-hans":
        return "这个问题需要列举多条条文，目前版本只能回答指定条号的条文。请说明具体条号，例如「第21条」。"
    return "這個問題需要列舉多條條文，目前版本只能回答指定條號的條文。請說明具體條號，例如「第21條」。"


def _toc_refusal(language: Language) -> str:
    if language == "en":
        return (
            "The best match is a gazette table-of-contents page: it lists issue numbers and sections, "
            "not article text. Please ask about a specific law or article."
        )
    if language == "zh-hans":
        return "这筆资料是公报目录页，只列出期号与栏目，没有条文内容。请改问具体法律名称或条号。"
    return "這筆資料是公報目錄頁，只列出期號與欄目，沒有條文內容。請改問具體法律名稱或條號。"


def _furniture_refusal(language: Language) -> str:
    """Refusal used when the best passage is gazette chrome, not article text."""
    if language == "en":
        return (
            "The top-ranked passage is gazette page furniture (layout markers and the issuing "
            "bureau), not article text, so it cannot be used as an answer. Please name a law and "
            "an article, for example \"Article 1 of the Macao Basic Law\"."
        )
    if language == "zh-hans":
        return (
            "检索到的最高排名段落只是公报页首（版面标记与机关名称），不含条文正文，"
            "因此无法作为答案。请提供具体法律名称与条号，例如「澳门基本法第一条」。"
        )
    return (
        "檢索到的最高排名段落只是公報頁首（版面標記與機關名稱），不含條文正文，"
        "因此無法作為答案。請提供具體法律名稱與條號，例如「澳門基本法第一條」。"
    )


def _is_enumeration_question(question: str) -> bool:
    """An article range needs enumeration; individually named articles do not."""
    if _ARTICLE_RANGE.search(question):
        return True
    if extract_article_numbers(question):
        return False
    normalized = normalize_text(question)
    return any(marker in normalized or marker in question for marker in _ENUMERATION_MARKERS)


def _requested_law_identifier(question: str) -> str | None:
    match = re.search(
        r"第\s*(\d{1,4})\s*/\s*(\d{2,4})(?:\s*/\s*M)?\s*號?\s*法律",
        question,
        re.IGNORECASE,
    )
    if not match:
        return None
    suffix = "/M" if "/M" in match.group(0).upper() else ""
    return f"{match.group(1)}/{match.group(2)}{suffix}"


def _is_table_of_contents(text: str) -> bool:
    """True when a passage is the gazette's navigation page, not its content."""
    lowered = text.lower()
    if _TOC_PDF_MARKER not in lowered:
        return False
    if any(marker in text for marker in _TOC_HEADING_MARKERS):
        return True
    # The scanned header renders as a column of "A" placeholders before the
    # table starts.
    return lowered.count("\na\n") >= 2 or lowered.startswith("a\na\n")

def _promote_explicit_identifiers(question: str, results: list[RetrievedChunk]) -> list[RetrievedChunk]:
    legal_ids = re.findall(r"(?<!\d)\d{1,4}/\d{2,4}(?!\d)", question)
    article_ids = re.findall(r"第\s*[0-9〇一二三四五六七八九十百千零]+\s*[條条]", question)
    # Naming a law is not naming an article. Promoting every chunk that mentions
    # 基本法 whenever the question mentions it too let "基本法" repeated a
    # hundred times push the law's page header to the top and answer with it.
    # The promotion now needs a resolvable article number alongside the name.
    mentions_basic_law = (
        "基本法" in question or "basic law" in question.lower()
    ) and bool(extract_article_numbers(question))
    boosted: list[RetrievedChunk] = []
    for result in results:
        source = f"{result.chunk.title}\n{result.chunk.text}".lower()
        boost = 0.0
        if mentions_basic_law and "基本法" in source:
            boost += 0.3
        if legal_ids:
            if any(identifier in result.chunk.title for identifier in legal_ids):
                boost += 0.8
            elif any(identifier in result.chunk.text for identifier in legal_ids):
                boost += 0.4
        boosted.append(RetrievedChunk(chunk=result.chunk, score=min(1.0, result.score + boost)))
    if legal_ids:
        title_matches = [item for item in boosted if any(identifier in item.chunk.title for identifier in legal_ids)]
        direct_matches = [
            item for item in boosted if any(identifier in item.chunk.text for identifier in legal_ids)
        ]
        if title_matches:
            boosted = title_matches
        elif direct_matches:
            boosted = direct_matches
    if mentions_basic_law:
        title_matches = [item for item in boosted if "基本法" in item.chunk.title]
        direct_matches = [item for item in boosted if "基本法" in item.chunk.text]
        if title_matches:
            boosted = title_matches
        elif direct_matches:
            boosted = direct_matches
    if article_ids:
        article_matches = [
            item for item in boosted
            if any(normalize_text(article) in normalize_text(item.chunk.text) for article in article_ids)
        ]
        if article_matches:
            boosted = [
                RetrievedChunk(chunk=item.chunk, score=min(1.0, item.score + 0.5))
                for item in article_matches
            ]
    boosted.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
    return boosted


# A cited passage has to look like an article, not like the printing furniture
# around it. The Basic Law's first chunk is the gazette header - a column of
# "A" placeholders, the Portuguese masthead and the issuing bureau - and it
# holds no article text at all. Answering "基本法" with it, at confidence 1.0,
# is a page header presented as the law.
_HEADER_MARKERS = (
    "português", "portugues", "boletim oficial", "governo da região administrativa",
    "direcção dos serviços", "direccao dos servicos", "home", "全文版本pdf",
)
_ARTICLE_BODY = re.compile(ARTICLE_REFERENCE_PATTERN)
_MIN_ARTICLE_TEXT = 20
# Lexical retrieval picks a page; it does not verify the article. It therefore
# has a ceiling below the certainty a resolved article reference earns.
_LEXICAL_CONFIDENCE_CEILING = 0.85
# A question made of one word repeated over and over has no information need to
# satisfy. "基本法" * 100 is not a question about the Basic Law.
_DEGENERATE_MIN_LENGTH = 8
_DEGENERATE_MAX_DISTINCT = 3


def _is_degenerate_question(question: str) -> bool:
    """True when the input repeats a handful of characters and says nothing.

    Scoring such input against a corpus always finds *something*: every
    document shares the repeated word. Answering it is how a header chunk
    reached confidence 1.0.
    """
    stripped = "".join(
        character for character in question
        if character.isalnum() or "\u3400" <= character <= "\u9fff"
    )
    if len(stripped) < _DEGENERATE_MIN_LENGTH:
        return False
    return len(set(stripped)) <= _DEGENERATE_MAX_DISTINCT


def _is_header_furniture(text: str) -> bool:
    """True when a passage is gazette chrome rather than legal content."""
    stripped = text.strip()
    if not stripped:
        return True
    letters = [char for char in stripped if char.isalpha()]
    if not letters:
        return True
    # Page headers are mostly single-letter columns; real text is not.
    single_letter_lines = sum(1 for line in stripped.splitlines() if len(line.strip()) <= 2)
    if single_letter_lines >= 2 and single_letter_lines / max(len(stripped.splitlines()), 1) >= 0.3:
        return True
    lowered = stripped.lower()
    # The masthead can precede the article text inside one chunk, so it only
    # disqualifies a passage that carries no article at all.
    if any(marker in lowered for marker in _HEADER_MARKERS) and not _ARTICLE_BODY.search(stripped):
        return True
    return len(stripped) < _MIN_ARTICLE_TEXT


def _carries_article_body(chunk: DocumentChunk, document: Document | None = None) -> bool:
    """True when the chunk publishes article text, not just a heading line.

    Table-of-contents and annex pages carry the structure of an article without
    its content, so both a heading and a body beneath it are required.
    """
    if chunk.language == "pt":
        number = section_article_number(chunk.section)
        article = extract_article_text(document, number) if document and number is not None else None
        if not article:
            return False
        body = article.partition("\n")[2].strip()
        first_line, _, rest = body.partition("\n")
        if re.fullmatch(r"\([^\n]+\)", first_line):
            body = rest.strip()
        return bool(re.search(r"[^\W\d_].*[.!?;][»”\"')]*\s*$", body, re.DOTALL))
    text = chunk.text
    if not _ARTICLE_BODY.search(text):
        return False
    body = _ARTICLE_BODY.sub(" ", text).strip()
    if len(body) < _MIN_ARTICLE_TEXT:
        # Short effective-date clauses are real provisions. Require the original
        # bounded article and a complete sentence, rather than trusting a TOC label.
        number = section_article_number(chunk.section)
        full_article = extract_article_text(document, number) if document and number is not None else None
        return bool(full_article and re.search(r"[。；;!?！？][”’」』）)]*\s*$", full_article))
    return not _is_header_furniture(text)


def _scan_source_pages(document: Document | None, section: str | None) -> list[int]:
    if not document or not document.scan_review or not section:
        return []
    return [page for page, _ in reviewed_article_pages(document).get(section, [])]


def _focused_snippet(question: str, text: str, max_chars: int = 1000) -> str:
    """Keep the actionable passage around the user's distinctive issue."""
    lowered = text.lower()
    terms = ["條", "条"]
    positions = [lowered.find(term) for term in terms if lowered.find(term) >= 0]
    if not positions or len(text) <= max_chars:
        return text[:max_chars]
    position = min(positions)
    start = max(0, position - 220)
    end = min(len(text), start + max_chars)
    return text[start:end].strip()


def _has_sufficient_cjk_coverage(question: str, results: list[RetrievedChunk]) -> bool:
    if not any("\u3400" <= char <= "\u9fff" for char in question):
        return True
    normalized_question = normalize_text(question)
    query_variants = query_term_sets(question)
    for result in results[:3]:
        source = normalize_text(f"{result.chunk.title}\n{result.chunk.text}")
        if normalized_question and normalized_question in source:
            return True
        source_terms = set(tokenize(result.chunk.text))
        for variant_index, query_terms in enumerate(query_variants):
            overlap = query_terms & source_terms
            coverage = len(overlap) / max(len(query_terms), 1)
            if variant_index and coverage >= 0.66:
                return True
            if not variant_index and len(overlap) >= 2 and coverage >= 0.35:
                return True
    return False



def _chunks_from_retriever(retriever: object) -> list[DocumentChunk]:
    """Recover the chunk list a retriever was built from.

    CLI, API and MCP entry points already hold the chunks, but tests and
    embedders only pass a retriever. Walking the small, known retriever
    implementations keeps QaService constructible from either.
    """
    seen: set[int] = set()
    stack: list[object] = [retriever]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        chunks = getattr(current, "_chunks", None)
        if isinstance(chunks, list) and chunks and isinstance(chunks[0], DocumentChunk):
            return chunks
        nested = getattr(current, "_retrievers", None)
        if isinstance(nested, list):
            stack.extend(item[0] if isinstance(item, tuple) else item for item in nested)
    return []


class QaService:
    def __init__(
        self,
        retriever: Retriever,
        abstain_below: float = 0.6,
        generator: AnswerGenerator | None = None,
        reranker: Reranker | None = None,
        project_id: str = "law-gazette",
        corpus_version: str = "unknown",
        source_checked_at: datetime | None = None,
        legal_content_last_changed_at: date | None = None,
        source_documents: list[Document] | None = None,
        supported_languages: tuple[str, ...] = ("zh-hant",),
        chunks: list[DocumentChunk] | None = None,
        retrieval_method: str = "lexical-baseline",
        article_versions: ArticleVersionIndex | None = None,
        as_of_date: date | None = None,
        unavailable_version_documents: set[str] | None = None,
    ) -> None:
        self.retriever = retriever
        self.retrieval_method = retrieval_method
        self.article_versions = article_versions
        self.as_of_date = as_of_date
        self.unavailable_version_documents = unavailable_version_documents or set()
        self.abstain_below = abstain_below
        self.generator = generator or ExtractiveAnswerGenerator()
        self.reranker = reranker
        self.project_id = project_id
        self.corpus_version = corpus_version
        self.source_checked_at = source_checked_at
        self.legal_content_last_changed_at = legal_content_last_changed_at
        self.source_documents = {document.document_id: document for document in source_documents or []}
        self.supported_languages = supported_languages
        indexed = chunks if chunks is not None else _chunks_from_retriever(retriever)
        self.chunks = indexed
        self.article_index = ArticleIndex(indexed, source_documents)
        self.toc_document_ids = {
            chunk.document_id for chunk in indexed if _is_table_of_contents(chunk.text)
        }
        self.structured_document_ids = {chunk.document_id for chunk in indexed if chunk.section}

    def _append_temporal_scope_citations(self, citations: list[Citation], question: str) -> None:
        """Expose a law's separate effective-date passage alongside its article."""
        temporal_markers = ("生效", "適用", "日期", "時間", "何時", "幾時", "哪天", "當時")
        if not any(marker in question for marker in temporal_markers):
            return
        sections_by_document: dict[str, set[str | None]] = {}
        for citation in citations:
            sections_by_document.setdefault(citation.document_id, set()).add(citation.section)

        for document_id, sections in sections_by_document.items():
            article_references = {section for section in sections if section}
            stable_article_references = frozenset(article_references)
            contexts: dict[str, DocumentChunk] = {}
            for chunk in self.chunks:
                if (
                    chunk.document_id != document_id
                    or chunk.section in sections
                    or not chunk.section
                    or not ("生效" in chunk.text or "時間上的適用" in chunk.text)
                ):
                    continue
                prior = contexts.get(chunk.section)
                if prior is None or len(chunk.text) > len(prior.text):
                    contexts[chunk.section] = chunk

            def context_priority(
                chunk: DocumentChunk,
                references: frozenset[str] = stable_article_references,
            ) -> tuple[bool, bool, int]:
                has_calendar_date = "年" in chunk.text and "月" in chunk.text and "日" in chunk.text
                names_requested_article = any(section in chunk.text for section in references)
                return has_calendar_date, names_requested_article, len(chunk.text)

            for context in sorted(contexts.values(), key=context_priority, reverse=True)[:2]:
                citations.append(
                    Citation(
                        document_id=context.document_id,
                        title=context.title,
                        department=context.department,
                        language=context.language,
                        source_url=context.source_url,
                        legal_status=context.status,
                        status_evidence=context.status_evidence,
                        snippet=context.text[:1000],
                        page=context.page,
                        section=context.section,
                        score=1.0,
                    )
                )

    def _unsupported_language_message(self, language: Language) -> str:
        """Say which languages exist, in a language the reader uses."""
        messages = {
            "zh-hant": (
                "本版本目前只支援繁體中文的官方法律資料查詢，葡文等其他語言尚未支援。"
                "請以繁體中文重新提問。"
            ),
            "zh-hans": (
                "本版本目前只支持繁体中文的官方法律资料查询，葡文等其他语言尚未支持。"
                "请以繁体中文重新提问。"
            ),
            "en": (
                "This release answers official legal-source questions in Traditional Chinese only. "
                "Portuguese and other languages are not supported yet; please re-ask in Traditional Chinese."
            ),
        }
        return messages[language]

    def _abstain_message(self, language: Language) -> str:
        messages = {
            "zh-hant": "目前版本只支援繁體中文官方資料查詢，且不提供個案法律意見。",
            "zh-hans": "当前版本只支持繁体中文官方资料查询，且不提供个案法律意见。",
            "en": "This release supports Traditional Chinese official-source queries only and does not provide case-specific legal advice.",
        }
        return messages[language]

    @staticmethod
    def _confidence_ceiling(question: str) -> float:
        """How much certainty the evidence can carry.

        A resolved article reference is checked against the article index, so
        it may claim certainty. Lexical similarity is a guess about which page
        a user meant, and it must never claim 1.0: repeating one law's name a
        hundred times used to reach 1.0 on a header chunk.
        """
        return 1.0 if extract_article_numbers(question) else _LEXICAL_CONFIDENCE_CEILING

    def _abstain(self, language: Language, reason: str, answer: str | None = None) -> QueryResult:
        messages = {
            "zh-hant": "目前版本只支援繁體中文官方資料查詢，且不提供個案法律意見。",
            "zh-hans": "当前版本只支持繁体中文官方资料查询，且不提供个案法律意见。",
            "en": "This release supports Traditional Chinese official-source queries only and does not provide case-specific legal advice.",
        }
        return QueryResult(
            project_id=self.project_id,
            corpus_version=self.corpus_version,
            retrieval_method=self.retrieval_method,
            source_checked_at=self.source_checked_at,
            legal_content_last_changed_at=self.legal_content_last_changed_at,
            answer=answer or messages[language],
            language=language,
            confidence=0.0,
            citations=[],
            abstained=True,
            reason=reason,
            source_language=None,
        )

    def _select_temporal_citations(self, citations: list[Citation], period: QueryPeriod | None,
                                  language: Language, *, require_all: bool,
                                  require_current_effect: bool,
                                  allow_publication_text: bool = False) -> list[Citation] | QueryResult:
        day = self.as_of_date or date.today()
        target_period = period or QueryPeriod(day, day, "day")
        def unverified_effect() -> QueryResult:
            result = self._abstain(language, "current legal effect not verified",
                                   "現有官方資料不足以確認所問條文版本目前是否生效，無法以公報文字代答現行規則。")
            if period is None:
                return result
            return result.model_copy(update={"query_period_start": period.start, "query_period_end": period.end})

        selected = []
        for position, citation in enumerate(citations):
            if citation.document_id in self.unavailable_version_documents:
                if not require_all and position > 0:
                    continue
                return self._abstain(language, "version dependency changed",
                    "官方修法或版本依據已變更，這部法律的適用期間需要重新核對，暫不能確認所問時間的條文版本。")
            key = (citation.document_id, section_article_number(citation.section))
            if require_current_effect:
                document = self.source_documents.get(citation.document_id)
                if (document is None or citation.legal_status != "active" or document.status != "active"
                        or not (citation.status_evidence or "").strip()
                        or (document.effective_date is not None and day < document.effective_date)):
                    if not require_all and position > 0:
                        continue
                    return unverified_effect()
            elif period is None and not any(not entry.publication_text_only for entry in (
                    self.article_versions.by_article.get(key, []) if self.article_versions else [])):
                selected.append(citation)
                continue
            try:
                if not self.article_versions or key[1] is None:
                    raise ValueError("no verified article version")
                version = self.article_versions.select(key[0], key[1], target_period,
                                                       allow_publication_text=allow_publication_text)
            except ValueError as exc:
                if not require_all and position > 0:
                    continue
                if require_current_effect:
                    return unverified_effect()
                if allow_publication_text and period is None and citation.complete_article:
                    # The caller asked for the collected Gazette text, without
                    # requesting a version valid on today's date.
                    selected.append(citation)
                    continue
                boundary = "multiple" in str(exc)
                entries = self.article_versions.by_article.get(key, []) if self.article_versions else []
                changes = sorted({entry.effective_from.isoformat() for entry in entries
                                  if target_period.start < entry.effective_from <= target_period.end})
                message = ("指定期間涉及多個版本，版本切換日為「" + "、".join(changes)
                           + "」。請指定切換前或切換後的具體日期。") if boundary else (
                    "目前未有足夠官方原文及日期依據確認這段期間的歷史版本，無法以最新條文代答。"
                    if period else "這條條文的版本核對日期尚未覆蓋今天，請先更新資料再查詢。")
                result = self._abstain(language, "historical version unavailable" if not boundary
                                       else "query period crosses article versions", message)
                return result.model_copy(update={"query_period_start": target_period.start,
                                                 "query_period_end": target_period.end})
            selected.append(citation.model_copy(update={
                "snippet": version.text, "section": version.section, "complete_article": True,
                "source_url": version.source_url, "page": version.source_pages[0] if version.source_pages else None,
                "source_pages": version.source_pages, "source_sha256": version.source_sha256,
                "effective_from": None if version.publication_text_only else version.effective_from,
                "effective_until": None if version.publication_text_only else version.effective_until,
                "version_verified_through": version.verified_through,
                "version_evidence_urls": version.evidence_urls,
                "version_applicability_notes": version.applicability_notes,
                # Text-version evidence alone is not a full legal-effect review.
                "legal_status": "unknown" if period and not require_current_effect else citation.legal_status,
            }))
        return selected

    def _answer_by_article(self, question: str, output_language: Language, top_k: int,
                           period: QueryPeriod | None = None, *,
                           require_current_effect: bool = False,
                           allow_publication_text: bool = False) -> QueryResult | None:
        """Resolve an explicit article reference, or abstain when it is ambiguous.

        Returning None hands the question back to lexical retrieval, which
        happens only when the article index is empty. A question that names an
        article but cannot be matched to one law must not be answered by
        similarity: that is exactly how the previous build reported article 11
        for a question about article 1.
        """
        requested_numbers = extract_article_numbers(question)
        if len(requested_numbers) > 10:
            return self._abstain(
                output_language,
                "listing question requires article enumeration",
                answer=_enumeration_refusal(output_language),
            )
        search_question = temporal_search_question(question, today=self.as_of_date)
        hits = self.article_index.resolve(search_question, limit=max(len(self.chunks), top_k, 5))
        # The index matches on the section label, and a table-of-contents page
        # carries the same labels without the article beneath them.
        hits = [chunk for chunk in hits if _carries_article_body(chunk, self.source_documents.get(chunk.document_id))]
        if not hits or not set(requested_numbers) <= {section_article_number(chunk.section) for chunk in hits}:
            if len(self.article_index.matching_document_ids(search_question)) == 1:
                # Preserve the existing machine-readable refusal category used by release evaluation.
                return self._abstain(
                    output_language,
                    "article reference without identifiable law",
                    answer=(
                        "已辨識所問法律，但現有資料未能提供所問的全部條文正文。請核對條號。"
                        if output_language == "zh-hant"
                        else self._abstain_message(output_language)
                    ),
                )
            example = self.article_index.example_law_title()
            hint = f"例如「{example}第一條」" if example else "請在問題中加入法律名稱"
            return self._abstain(
                output_language,
                "article reference without identifiable law",
                answer=(
                    "無法在已收錄法例中確認指定的法律及條號。"
                    f"請核對法律名稱或編號；如果未收錄，現有資料無法確認。{hint}。"
                    if output_language == "zh-hant"
                    else self._abstain_message(output_language)
                ),
            )
        article_chunks: dict[tuple[str, object], DocumentChunk] = {}
        for chunk in hits:
            article_chunks.setdefault((chunk.document_id, section_article_number(chunk.section)), chunk)
        citations = []
        for chunk in article_chunks.values():
            document = self.source_documents.get(chunk.document_id)
            number = section_article_number(chunk.section)
            full_article = extract_article_text(document, number) if document and number is not None else None
            scan_pages = _scan_source_pages(document, chunk.section)
            citations.append(
                Citation(
                    document_id=chunk.document_id,
                    title=chunk.title,
                    department=chunk.department,
                    language=chunk.language,
                    source_url=chunk.source_url,
                    legal_status=chunk.status,
                    status_evidence=self.source_documents.get(chunk.document_id).status_evidence
                    if self.source_documents.get(chunk.document_id)
                    else None,
                    snippet=full_article or chunk.text[:1000],
                    page=scan_pages[0] if scan_pages else chunk.page,
                    section=chunk.section,
                    score=1.0,
                    complete_article=full_article is not None,
                    source_sha256=document.content_hash if document and scan_pages else None,
                    source_pages=scan_pages,
                )
            )
        selected = self._select_temporal_citations(citations, period, output_language, require_all=True,
                                                   require_current_effect=require_current_effect,
                                                   allow_publication_text=allow_publication_text)
        if isinstance(selected, QueryResult):
            return selected
        citations = selected
        if period is None and not require_current_effect:
            self._append_temporal_scope_citations(citations, question)
        answer = self.generator.generate(question, output_language, citations)
        if not citations_are_valid(answer, citations):
            answer = ExtractiveAnswerGenerator().generate(question, output_language, citations)
        return QueryResult(
            project_id=self.project_id,
            corpus_version=self.corpus_version,
            retrieval_method=self.retrieval_method,
            source_checked_at=self.source_checked_at,
            legal_content_last_changed_at=self.legal_content_last_changed_at,
            answer=answer,
            language=output_language,
            confidence=1.0,
            citations=citations,
            abstained=False,
            citation_validated=True,
            source_language=citations[0].language if citations else None,
            query_period_start=period.start if period else None,
            query_period_end=period.end if period else None,
        )

    def answer(self, question: str, language: Language | None = None, top_k: int = 5) -> QueryResult:
        # "Nothing was asked" is not "a language this release does not
        # support". The old order answered "" and "？" with an English note
        # about Traditional Chinese, blaming the user's language for an empty
        # question. The reply language follows the requested one only when this
        # release supports it; the note is written in the project default.
        if not has_question_content(question):
            chosen: Language = language if language in self.supported_languages else _DEFAULT_LANGUAGE
            return self._abstain(
                chosen,
                "empty question",
                answer="請提供要查詢的法律問題，例如「澳門基本法第一條規定了甚麼？」。",
            )
        if _is_degenerate_question(question):
            # The requested language does not matter here: the problem is the
            # evidence, not the language. Repeated input scores against every
            # document that repeats the word, and the top hit is arbitrary.
            return self._abstain(
                language if language in self.supported_languages else _DEFAULT_LANGUAGE,
                "insufficient evidence",
                answer=(
                    "問題只重複了同一個詞，無法判斷你想查哪一部法律的哪一條條文。"
                    "請提供具體法律名稱與條號，例如「澳門基本法第一條規定了甚麼？」。"
                ),
            )
        output_language = language or detect_language(question)
        if output_language not in self.supported_languages:
            # The refusal is written in a language the user can read: their own
            # when the release supports it, otherwise this project's default.
            # It also says "not supported yet" rather than "out of scope",
            # because Portuguese is an official language of Macau, not a
            # question outside the subject.
            refusal = refusal_language(question, self.supported_languages, _DEFAULT_LANGUAGE)
            return self._abstain(
                refusal,
                "unsupported language",
                answer=self._unsupported_language_message(refusal),
            )
        if (any(marker in question.lower() for marker in _LEGAL_ADVICE_MARKERS)
                or _CANTONESE_CASE_JUDGMENT.search(question) or _PERSONAL_COMPENSATION_AMOUNT.search(question)):
            return self._abstain(output_language, "out of scope: legal advice or personal case judgment")
        try:
            period = parse_query_period(question, today=self.as_of_date)
        except ValueError:
            return self._abstain(output_language, "invalid or multiple query dates",
                                 "無法確認查詢時間：日期無效、包含多個日期，或時間範圍不明確。請提供一個具體有效日期，或分開查詢不同日期的版本。")
        today = self.as_of_date or date.today()
        asks_current = bool(_CURRENT_EFFECT_QUERY.search(question))
        current_period = period is None or period.start == period.end == today
        if asks_current and not current_period:
            return self._abstain(output_language, "invalid or multiple query dates",
                                 "問題同時提到現行版本和另一個日期或期間，請分開查詢，以免混用不同日期的條文。")
        publication_request = not asks_current and _is_publication_text_only(question, self.article_index)
        dated_publication_request = (not current_period and not asks_current and _is_publication_text_only(
            temporal_search_question(question, today=self.as_of_date), self.article_index))
        require_current_effect = current_period and not publication_request
        if _is_enumeration_question(question):
            return self._abstain(
                output_language,
                "listing question requires article enumeration",
                answer=_enumeration_refusal(output_language),
            )
        requested_law_id = _requested_law_identifier(question)
        if requested_law_id:
            normalized_id = requested_law_id.replace("/", "").upper()
            exact_documents = [
                document for document in self.source_documents.values()
                if normalized_id in re.sub(r"[^0-9A-Z]", "", document.title.upper())
            ]
            if exact_documents and not any(document.retrieval_eligible for document in exact_documents):
                return self._abstain(
                    output_language,
                    "explicit law source has no retrievable article text",
                    answer=f"已找到第{requested_law_id}號法律的官方資料，但該頁未收錄可檢索的法條正文，無法確認你問的內容。",
                )
        search_question = temporal_search_question(question, today=self.as_of_date)
        named_law_ids = self.article_index.matching_document_ids(search_question)
        if not named_law_ids and self.article_index.has_jurisdiction_conflict(question):
            return self._abstain(output_language, "named law jurisdiction does not match collected source",
                                 "所問法律的地區身分與已收錄法源不符，無法用澳門法律代答。請核對法名及地區；現有資料不足以提供該法律原文。")
        if requested_law_id and not named_law_ids:
            return self._abstain(output_language, "explicit law identity not resolved",
                                 "無法確認所問法號與法名對應同一份已收錄法律；現有資料不足以提供該法律原文。")
        if extract_article_numbers(question):
            resolved = self._answer_by_article(question, output_language, top_k, period,
                                               require_current_effect=require_current_effect,
                                               allow_publication_text=publication_request or dated_publication_request)
            if resolved is not None:
                return resolved
        # An explicit private-sector scope excludes civil-service rules and
        # unversioned quotations in amendment documents for this topic.
        if (self.project_id == "law-gazette" and not named_law_ids and not requested_law_id
                and "年假" in search_question
                and re.search(r"私(?:人|營)(?:公司|企業|機構|僱主)", search_question)
                and not re.search(r"公務員|公共行政|公營|比較|對比", search_question)):
            labor_law = "第7/2008號法律《勞動關係法》"
            named_law_ids = self.article_index.matching_document_ids(labor_law)
            if (named_law_ids and re.search(r"點計|怎麼計|如何計|幾多日|多少日|日數", search_question)
                    and not re.search(r"離職|辭職|解僱|折算工資|補償|安排|累積|結轉|扣|分段|收回", search_question)):
                resolved = self._answer_by_article(f"{labor_law}第四十六條", output_language, top_k, period,
                                                   require_current_effect=require_current_effect)
                if resolved is not None:
                    return resolved
        candidate_count = max(top_k * 20, 100)
        topic_question = self.article_index.reranking_question(search_question)
        # In the lexical fallback the law name can fill the entire candidate
        # pool with headings and boilerplate. Resolve the source separately,
        # then search its substantive topic instead of repeating its name.
        candidate_question = topic_question if self.retrieval_method != "local-semantic-hybrid" else search_question
        def retrieve_candidates(language=None):
            scoped_search = getattr(self.retriever, "search_scoped", None)
            if named_law_ids and scoped_search:
                return scoped_search(candidate_question, named_law_ids, top_k=candidate_count, language=language)
            return self.retriever.search(candidate_question, top_k=candidate_count, language=language)

        same_language_results = retrieve_candidates(output_language)
        def query_candidates(items):
            if named_law_ids:
                items = [item for item in items if item.chunk.document_id in named_law_ids]
            if self.retrieval_method == "local-semantic-hybrid":
                items = [item for item in items if item.chunk.section
                         or item.chunk.document_id not in self.structured_document_ids]
            return items

        same_language_results = query_candidates(same_language_results)
        ranking_question = topic_question
        if self.reranker:
            same_language_results = self.reranker.rerank(ranking_question, same_language_results)
        same_language_results = _promote_explicit_identifiers(question, same_language_results)
        # When the release supports exactly one language, cross-language retrieval
        # returns the same chunks as the same-language pass. Skipping it halves the
        # per-query cost on a corpus of long gazette documents.
        if len(self.supported_languages) == 1:
            cross_language_results = same_language_results
        else:
            cross_language_results = retrieve_candidates()
            cross_language_results = query_candidates(cross_language_results)
            if self.reranker:
                cross_language_results = self.reranker.rerank(ranking_question, cross_language_results)
            cross_language_results = _promote_explicit_identifiers(question, cross_language_results)
        fused: dict[str, RetrievedChunk] = {}
        for item in cross_language_results:
            prior = fused.get(item.chunk.chunk_id)
            if prior is None or item.score > prior.score:
                fused[item.chunk.chunk_id] = item
        for item in same_language_results:
            preferred = RetrievedChunk(chunk=item.chunk, score=min(1.0, item.score + 0.05))
            prior = fused.get(item.chunk.chunk_id)
            if prior is None or preferred.score >= prior.score:
                fused[item.chunk.chunk_id] = preferred
        ranked = sorted(fused.values(), key=lambda item: (-item.score, item.chunk.chunk_id))
        ranked = _promote_explicit_identifiers(question, ranked)
        if named_law_ids:
            ranked = [item for item in ranked if item.chunk.document_id in named_law_ids]
        results = unique_article_results(ranked, top_k)
        # A gazette issue's table-of-contents page is a valid answer to "what is
        # in issue 12" but never to a question about a law's content. Keeping it
        # in the list until it wins outright made the answer a refusal even when
        # a real law page had also been retrieved.
        content_results = [
            item for item in results if item.chunk.document_id not in self.toc_document_ids
        ]
        if content_results:
            results = content_results
        elif results:
            return self._abstain(
                output_language,
                "table-of-contents page only",
                answer=_toc_refusal(output_language),
            )
        # A cited passage must publish article text. Without this the header
        # chunk of the Basic Law (a column of "A", the Portuguese masthead and
        # the bureau name) was returned as the answer to "基本法" at 1.0. Look
        # deeper in the ranking before refusing: deduplication keeps only one
        # chunk per document, and that one chunk may be the furniture.
        article_question = bool(extract_article_numbers(question))
        readable = [
            item
            for item in results
            if (
                _carries_article_body(item.chunk, self.source_documents.get(item.chunk.document_id))
                if article_question
                else (not _is_header_furniture(item.chunk.text)
                      or _carries_article_body(item.chunk, self.source_documents.get(item.chunk.document_id)))
            )
        ]
        if readable:
            results = readable
        elif results:
            deeper = unique_article_results(
                [
                    item for item in ranked
                    if item.chunk.document_id not in self.toc_document_ids
                    and (
                        _carries_article_body(item.chunk, self.source_documents.get(item.chunk.document_id))
                        if article_question
                        else (not _is_header_furniture(item.chunk.text)
                              or _carries_article_body(item.chunk, self.source_documents.get(item.chunk.document_id)))
                    )
                ],
                top_k,
            )
            if deeper:
                results = deeper
            else:
                return self._abstain(
                    output_language,
                    "passage is page furniture, not article text",
                    answer=_furniture_refusal(output_language),
                )
        effective_threshold = self.abstain_below if same_language_results and same_language_results[0].score >= self.abstain_below else 0.35
        results = [item for item in results if item.score >= effective_threshold]
        if (
            not results
            or results[0].score < effective_threshold
            or (self.retrieval_method != "local-semantic-hybrid"
                and not _has_sufficient_cjk_coverage(candidate_question, results)
                and not (named_law_ids and duration_heading_matches(topic_question, results[0].chunk.text)))
        ):
            return QueryResult(
                project_id=self.project_id,
                corpus_version=self.corpus_version,
                retrieval_method=self.retrieval_method,
                source_checked_at=self.source_checked_at,
                legal_content_last_changed_at=self.legal_content_last_changed_at,
                answer=(
                    "暂时无法从已收录的官方资料中确认这个问题。请缩小问题范围，或直接查看相关政府部门的官方页面。"
                    if output_language == "zh-hans"
                    else (
                        "暫時無法從已收錄的官方資料確認這個問題。請縮小問題範圍，或直接查看相關政府部門的官方頁面。"
                        if output_language == "zh-hant"
                        else "I cannot confirm this from the currently indexed official sources. Please narrow the question or consult the relevant government department."
                    )
                ),
                language=output_language,
                confidence=0.0,
                citations=[],
                abstained=True,
                reason="insufficient evidence",
            )

        citations = []
        for item in results[:top_k]:
            document = self.source_documents.get(item.chunk.document_id)
            article_number = section_article_number(item.chunk.section)
            full_article = (
                extract_article_text(document, article_number)
                if document and article_number is not None
                else None
            )
            scan_pages = _scan_source_pages(document, item.chunk.section)
            citations.append(Citation(
                document_id=item.chunk.document_id,
                title=item.chunk.title,
                department=item.chunk.department,
                language=item.chunk.language,
                source_url=item.chunk.source_url,
                legal_status=item.chunk.status,
                status_evidence=self.source_documents.get(item.chunk.document_id).status_evidence
                if self.source_documents.get(item.chunk.document_id)
                else None,
                snippet=full_article or _focused_snippet(question, item.chunk.text),
                page=scan_pages[0] if scan_pages else item.chunk.page,
                section=item.chunk.section,
                score=round(item.score, 4),
                complete_article=full_article is not None,
                source_sha256=document.content_hash if document and scan_pages else None,
                source_pages=scan_pages,
            ))
        selected = self._select_temporal_citations(citations, period, output_language, require_all=False,
                                                   require_current_effect=require_current_effect)
        if isinstance(selected, QueryResult):
            return selected
        citations = selected
        if period is None and not require_current_effect:
            self._append_temporal_scope_citations(citations, question)
        generation_fallback = False
        try:
            answer = self.generator.generate(question, output_language, citations)
        except (RuntimeError, ValueError, OSError, TimeoutError):
            answer = ""
            generation_fallback = True
        if not citations_are_valid(answer, citations):
            answer = ExtractiveAnswerGenerator().generate(question, output_language, citations)
            generation_fallback = True
        return QueryResult(
            project_id=self.project_id,
            corpus_version=self.corpus_version,
            retrieval_method=self.retrieval_method,
            source_checked_at=self.source_checked_at,
            legal_content_last_changed_at=self.legal_content_last_changed_at,
            answer=answer,
            language=output_language,
            confidence=round(min(results[0].score, self._confidence_ceiling(question)), 4),
            citations=citations,
            abstained=False,
            citation_validated=True,
            generation_fallback=generation_fallback,
            source_language=citations[0].language if citations else None,
            query_period_start=period.start if period else None,
            query_period_end=period.end if period else None,
        )
