from __future__ import annotations

import hashlib
import json
import math
import re
import time
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from .models import Document, Language

_ARTICLE_HEADING_LINE = re.compile(
    r"(?m)^[\"“‘「『]?(?:第\s*[0-9〇零一二兩三四五六七八九十百千]+\s*[條条]|獨一條)[\"”’」』]?\s*$"
)


class _VisibleTextParser(HTMLParser):
    _ignored_tags: ClassVar[set[str]] = {
        "script",
        "style",
        "noscript",
        "svg",
        "template",
        "header",
        "nav",
        "footer",
        "aside",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.main_parts: list[str] = []
        self.title_parts: list[str] = []
        self._ignored_depth = 0
        self._in_title = False
        self._main_depth = 0
        self._main_found = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())
        if self._main_depth and tag == "div":
            self._main_depth += 1
        elif not self._main_found and tag == "div" and "mce-content-body" in classes:
            self._main_found = True
            self._main_depth = 1
        if tag in self._ignored_tags:
            self._ignored_depth += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._main_depth and tag == "div":
            self._main_depth -= 1
        if tag in self._ignored_tags and self._ignored_depth:
            self._ignored_depth -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        cleaned = re.sub(r"\s+", " ", data).strip()
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        self.parts.append(cleaned)
        if self._main_depth:
            self.main_parts.append(cleaned)


def extract_html_text(html: str) -> tuple[str, str]:
    parser = _VisibleTextParser()
    parser.feed(html)
    title = " ".join(parser.title_parts).strip() or "Untitled official page"
    text = "\n".join(parser.main_parts if parser._main_found else parser.parts).strip()
    return title, text


def _heading_key(value: str) -> str:
    return re.sub(r"[\s《》〈〉]", "", value)


class _LawBodyParser(_VisibleTextParser):
    """Select one exact h2 law inside the official content container, failing closed."""

    def __init__(self, heading: str) -> None:
        super().__init__()
        self.heading = _heading_key(heading)
        self.content_depth = 0
        self.in_heading = False
        self.heading_parts: list[str] = []
        self.active = False
        self.matches = 0
        self.body_parts: list[str] = []
        self.paragraph_start = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        tag = tag.lower()
        if tag == "p":
            self.paragraph_start = True
        if tag == "div":
            if self.content_depth:
                self.content_depth += 1
            elif dict(attrs).get("id") == "content":
                self.content_depth = 1
        if self.content_depth and not self._ignored_depth and tag in {"h1", "h2"}:
            self.active = False
            self.in_heading = tag == "h2"
            self.heading_parts = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "h2" and self.in_heading:
            heading = " ".join(self.heading_parts)
            self.in_heading = False
            if _heading_key(heading) == self.heading:
                self.matches += 1
                self.active = True
                self.body_parts.append(heading)
        if tag == "div" and self.content_depth:
            self.content_depth -= 1
            if not self.content_depth:
                self.active = False
        super().handle_endtag(tag)

    def handle_data(self, data):
        if self._ignored_depth or not self.content_depth:
            return
        cleaned = re.sub(r"\s+", " ", data).strip()
        if not cleaned:
            return
        plain_article = re.match(r"^\s*(第\s*[0-9〇零一二兩三四五六七八九十百千]+條)　+(.+)", data, re.DOTALL)
        if self.in_heading:
            self.heading_parts.append(cleaned)
        elif self.active:
            if self.paragraph_start and plain_article:
                self.body_parts.extend((plain_article.group(1), re.sub(r"\s+", " ", plain_article.group(2)).strip()))
            else:
                self.body_parts.append(cleaned)
        self.paragraph_start = False


def extract_law_body(html: str, heading: str) -> str:
    parser = _LawBodyParser(heading)
    parser.feed(html)
    if parser.matches != 1:
        raise ValueError(f"expected one law body heading; found {parser.matches}: {heading}")
    if parser.content_depth:
        raise ValueError("law body container has no closing boundary")
    return "\n".join(parser.body_parts).strip()


class _RefreshParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.targets: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag.lower() == "meta" and (attributes.get("http-equiv") or "").lower() == "refresh":
            match = re.fullmatch(r"\s*\d+(?:\.\d+)?\s*;\s*url\s*=\s*(.*?)\s*", attributes.get("content") or "", re.IGNORECASE)
            if match:
                self.targets.append(match.group(1).strip("\"'"))


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._label: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._label = []

    def handle_data(self, data: str) -> None:
        if self._href is not None and data.strip():
            self._label.append(data.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._label)))
            self._href = None


def discover_service_links(html: str, base_url: str, language: Language) -> list[dict[str, str]]:
    """Find same-language MacauGov service detail pages on a directory page."""
    parser = _AnchorParser()
    parser.feed(html)
    base_host = urlparse(base_url).netloc
    expected_prefix = f"/{language}/services/"
    found: dict[str, str] = {}
    for href, label in parser.links:
        if not href or not label:
            continue
        absolute = urljoin(base_url, href)
        parsed = urlparse(absolute)
        if parsed.netloc != base_host or not parsed.path.startswith(expected_prefix):
            continue
        url = parsed._replace(query="", fragment="").geturl()
        found.setdefault(url, label)
    return [{"url": url, "title": title} for url, title in sorted(found.items())]


def fetch_html(url: str, timeout: int = 30, *, _redirect_chain: tuple[str, ...] = ()) -> tuple[str, bytes]:
    if url in _redirect_chain or len(_redirect_chain) >= 5:
        raise ValueError("HTML redirect loop or hop limit exceeded")
    request = Request(url, headers={"User-Agent": "MacauGov-RAG/0.1 (+research prototype)"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read()
        charset = response.headers.get_content_charset()
        resolved_url = response.geturl()
    text = _decode_html(raw, charset)
    parser = _RefreshParser()
    parser.feed(text)
    if parser.targets:
        if len(parser.targets) != 1:
            raise ValueError("ambiguous HTML redirect targets")
        target = urljoin(resolved_url, parser.targets[0])
        parsed = urlparse(target)
        official_hosts = {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo"}
        if parsed.scheme != "https" or parsed.hostname not in official_hosts:
            raise ValueError("HTML redirect target is outside official sources")
        return fetch_html(target, timeout, _redirect_chain=(*_redirect_chain, url))
    return text, raw


def _decode_html(raw: bytes, charset: str | None) -> str:
    if charset:
        try:
            declared_text = raw.decode(charset, errors="replace")
            if "�" not in declared_text:
                return declared_text
        except LookupError:
            pass
    candidates = [charset, "utf-8", "big5", "cp950", "big5hkscs", "gb18030", "latin-1"]
    decoded: list[tuple[float, str]] = []
    for encoding in candidates:
        if not encoding:
            continue
        try:
            text = raw.decode(encoding, errors="replace")
        except LookupError:
            continue
        cjk_count = sum("\u3400" <= char <= "\u9fff" for char in text)
        replacement_count = text.count("�")
        score = cjk_count * 2 - replacement_count * 10
        decoded.append((score, text))
    return max(decoded, key=lambda item: item[0])[1]


def decode_html_snapshot(raw: bytes) -> tuple[str, bytes]:
    """Decode saved official bytes without silently replacing legal characters."""
    declared = re.search(rb"charset\s*=\s*[\"']?([A-Za-z0-9_-]+)", raw[:4096], re.IGNORECASE)
    candidates = [
        declared.group(1).decode("ascii") if declared else None,
        "utf-8", "utf-8-sig", "big5", "cp950", "big5hkscs", "gb18030",
    ]
    for encoding in candidates:
        if not encoding:
            continue
        try:
            return raw.decode(encoding), raw
        except (UnicodeDecodeError, LookupError):
            continue
    raise ValueError("could not decode saved official HTML without replacement characters")


def fetch_bytes(url: str, timeout: int = 45) -> bytes:
    request = Request(url, headers={"User-Agent": "MacauGov-RAG/0.1 (+research prototype)"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def document_from_html(spec: dict[str, Any], html: str, raw: bytes) -> Document:
    title, text = extract_html_text(html)
    page_text = text
    selection = spec.get("text_selection")
    if selection:
        if spec.get("scope") != "national_law_in_macao":
            raise ValueError("law body selections require explicit national law scope")
        if selection.get("kind") not in {"articles", "resolution"} or not selection.get("heading"):
            raise ValueError("invalid law body heading selection")
        if _heading_key(selection["heading"]) != _heading_key(spec.get("title", "")):
            raise ValueError("law body heading does not match registry title")
        if selection["kind"] == "resolution" and not selection["heading"].endswith("決議"):
            raise ValueError("unnumbered national body must be a resolution")
        text = extract_law_body(html, selection["heading"])
    if len(text) < 40:
        raise ValueError(f"source page has too little visible text: {spec['url']}")
    language: Language = spec["language"]
    now = datetime.now(UTC)
    last_updated_match = re.search(
        r"(?:最後更新時間|最后更新时间|最後修訂日期|最后修订日期|Last updated|Last modified|Last revised)"
        r"\s*[:：]?\s*(\d{4}-\d{2}-\d{2})",
        page_text,
        flags=re.IGNORECASE,
    )
    last_updated = date.fromisoformat(last_updated_match.group(1)) if last_updated_match else None
    published_match = re.search(
        r"刊登日期\s*[:：]?\s*\n?\s*(\d{4})[./-](\d{1,2})[./-](\d{1,2})",
        page_text,
    )
    published_date = (
        date(*(int(value) for value in published_match.groups()))
        if published_match
        else spec.get("published_date")
    )
    department_match = re.search(
        r"(?im)^\s*(?:資料提供|资料提供|Provided by|Content provider)\s*[:：]\s*\n?\s*([^\n]+)",
        text,
    )
    department = department_match.group(1).strip() if department_match else spec["department"]
    normalized = "".join(text.split())
    status = spec.get("status", "unknown")
    status_evidence = spec.get("status_evidence")
    notice = re.search(
        r"本法規已被(?P<authority>第[0-9〇零一二兩三四五六七八九十百千/年月M]+(?:號法律|號法令))"
        r"(?P<conclusion>確認為不生效|廢止)",
        normalized,
    )
    if notice:
        status = "never_effective" if notice.group("conclusion") == "確認為不生效" else "expired"
        status_evidence = notice.group(0)
    retrieval_eligible = True
    if spec.get("document_type") == "law":
        retrieval_eligible = bool(_ARTICLE_HEADING_LINE.search(text))
        if selection:
            if selection["kind"] == "resolution":
                retrieval_eligible = True
            elif not retrieval_eligible:
                raise ValueError("selected national law body contains no article headings")
    return Document(
        document_id=spec["source_id"],
        title=spec.get("title") or title,
        department=department,
        language=language,
        document_type=spec.get("document_type", "service"),
        source_url=spec["url"],
        parent_document_id=spec.get("parent_document_id"),
        published_date=published_date,
        effective_date=spec.get("effective_date"),
        last_updated=last_updated,
        version=spec.get("version"),
        status=status,
        status_evidence=status_evidence,
        retrieval_eligible=retrieval_eligible,
        content_hash=hashlib.sha256(raw).hexdigest(),
        crawl_time=now,
        text=text,
    )


def crawl_registry(
    registry_path: str | Path,
    raw_dir: str | Path,
    output_path: str | Path,
    timeout: int = 30,
    max_services_per_language: int = 0,
    request_interval: float = 0.3,
) -> int:
    registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    raw_root = Path(raw_dir)
    raw_root.mkdir(parents=True, exist_ok=True)
    documents: list[Document] = []
    request_count = 0

    def fetch(url: str) -> tuple[str, bytes]:
        nonlocal request_count
        if request_count:
            time.sleep(max(0.0, request_interval))
        request_count += 1
        return fetch_html(url, timeout=timeout)

    def fetch_file(url: str) -> bytes:
        nonlocal request_count
        if request_count:
            time.sleep(max(0.0, request_interval))
        request_count += 1
        return fetch_bytes(url, timeout=max(timeout, 45))

    for spec in registry:
        if spec.get("source_format") == "pdf":
            from .pdf import document_from_pdf

            pdf_bytes = fetch_file(spec["file_url"])
            pdf_id = spec["source_id"]
            (raw_root / f"{pdf_id}.pdf").write_bytes(pdf_bytes)
            pdf_spec = {
                **spec,
                "document_id": pdf_id,
                "source_url": spec.get("source_url", spec["url"]),
            }
            documents.append(document_from_pdf(pdf_spec, pdf_bytes))
            continue
        html, raw = fetch(spec["url"])
        (raw_root / f"{spec['source_id']}.html").write_bytes(raw)
        documents.append(document_from_html(spec, html, raw))
        if spec.get("file_url"):
            from .pdf import document_from_pdf

            pdf_bytes = fetch_file(spec["file_url"])
            pdf_id = spec.get("pdf_document_id", f"{spec['source_id']}-pdf")
            pdf_title = spec.get("pdf_title", spec.get("title") or documents[-1].title)
            pdf_spec = {
                **spec,
                "document_id": pdf_id,
                "title": pdf_title,
                "source_url": spec["url"],
                "file_url": spec["file_url"],
            }
            (raw_root / f"{pdf_id}.pdf").write_bytes(pdf_bytes)
            documents.append(document_from_pdf(pdf_spec, pdf_bytes))
        if max_services_per_language and spec.get("source_family", "services") == "services":
            candidates = discover_service_links(html, spec["url"], spec["language"])
            pages_needed = max(1, math.ceil(max_services_per_language / 20))
            for page_number in range(2, pages_needed + 1):
                page_url = urljoin(spec["url"], f"page/{page_number}/")
                page_html, page_raw = fetch(page_url)
                (raw_root / f"{spec['source_id']}-page-{page_number}.html").write_bytes(page_raw)
                candidates.extend(discover_service_links(page_html, page_url, spec["language"]))
            unique_candidates = list({candidate["url"]: candidate for candidate in candidates}.values())
            for candidate in unique_candidates[:max_services_per_language]:
                slug = urlparse(candidate["url"]).path.rstrip("/").split("/")[-1]
                detail_spec = {
                    **spec,
                    "source_id": f"{spec['source_id']}-{slug}",
                    "parent_document_id": f"service-{slug}",
                    "url": candidate["url"],
                }
                detail_html, detail_raw = fetch(candidate["url"])
                (raw_root / f"{detail_spec['source_id']}.html").write_bytes(detail_raw)
                documents.append(document_from_html(detail_spec, detail_html, detail_raw))
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(document.model_dump(mode="json"), ensure_ascii=False) for document in documents) + "\n",
        encoding="utf-8",
    )
    return len(documents)
