from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, urlunparse
from xml.etree import ElementTree

_DOCUMENT_SUFFIXES = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".ods", ".zip")
_OFFICIAL_SUFFIXES = (
    ".gov.mo",
    ".dsaj.gov.mo",
    ".bo.dsaj.gov.mo",
)
_EXPLICIT_OFFICIAL_HOSTS = {"www.ccac.org.mo"}


@dataclass(frozen=True)
class DiscoveredLink:
    url: str
    label: str
    language: str
    source_url: str
    source_family: str
    document_type: str
    official_host: bool
    is_attachment: bool
    published_date: str | None = None


class _LinkParser(HTMLParser):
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


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def normalise_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse((parsed.scheme, parsed.netloc.lower(), parsed.path or "/", "", parsed.query, ""))


def is_official_host(url: str, extra_hosts: set[str] | None = None) -> bool:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return host == "gov.mo" or host.endswith(_OFFICIAL_SUFFIXES) or host in (_EXPLICIT_OFFICIAL_HOSTS | (extra_hosts or set()))


def infer_language(url: str, fallback: str = "zh-hant") -> str:
    path = urlparse(url).path.lower()
    if "/zh-hans" in path or "/zh_cn" in path or "/zh-cn" in path:
        return "zh-hans"
    if "/en/" in path or path.endswith("/en") or "lang=en" in url.lower():
        return "en"
    return fallback


def classify_url(url: str, label: str = "") -> tuple[str, str, bool]:
    lower = url.lower()
    path = urlparse(url).path.lower()
    is_attachment = path.endswith(_DOCUMENT_SUFFIXES) or any(token in lower for token in ("/download", "/attachment", "/file/"))
    if is_attachment:
        return "attachment", "attachment", True
    if "/services/" in path:
        return "service-detail", "services", False
    if "/bo/a/link/" in path or "/legis/" in path or "/bo/i/" in path or "/bo/ii/" in path:
        return "law", "law", False
    if "/news/" in path or "rss" in lower or "/api/rss/" in lower:
        return "news", "news", False
    if "/announcements/" in path or "/notice" in path:
        return "announcement", "announcements", False
    if "/event" in path:
        return "event", "events", False
    if "/statistic" in path or "dsec.gov.mo" in lower:
        return "statistic", "statistics", False
    if "/form" in path:
        return "form", "forms", False
    if "/policy" in path or "/plan" in path or "/promotion" in path:
        return "policy", "policy", False
    return "official-page", "official", False


def discover_links(
    html: str,
    source_url: str,
    language: str = "zh-hant",
    source_family: str = "official",
    include_external: bool = False,
    extra_official_hosts: set[str] | None = None,
) -> list[DiscoveredLink]:
    parser = _LinkParser()
    parser.feed(html)
    discovered: dict[str, DiscoveredLink] = {}
    base_host = urlparse(source_url).netloc.lower()
    for href, label in parser.links:
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = normalise_url(urljoin(source_url, href))
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        official = is_official_host(absolute, extra_official_hosts)
        if not include_external and not official and parsed.netloc.lower() != base_host:
            continue
        document_type, family, attachment = classify_url(absolute, label)
        candidate = DiscoveredLink(
            url=absolute,
            label=re.sub(r"\s+", " ", label).strip() or absolute,
            language=infer_language(absolute, language),
            source_url=source_url,
            source_family=family if family != "official" else source_family,
            document_type=document_type,
            official_host=official,
            is_attachment=attachment,
        )
        discovered.setdefault(absolute, candidate)
    return sorted(discovered.values(), key=lambda item: item.url)


def discover_feed_links(xml_text: str, source_url: str, language: str = "zh-hant") -> list[DiscoveredLink]:
    """Extract official item URLs from RSS/Atom without indexing feed markup."""
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return []
    links: dict[str, DiscoveredLink] = {}
    for item in root.findall(".//item") + root.findall(".//{*}entry"):
        title = next((node.text or "" for node in item.findall("title") + item.findall("{*}title") if (node.text or "").strip()), "")
        date_text = next((node.text or "" for node in item if _local_name(node.tag) in {"pubDate", "published", "updated"} and (node.text or "").strip()), "")
        published_date = None
        if date_text:
            try:
                published_date = parsedate_to_datetime(date_text).date().isoformat()
            except (TypeError, ValueError, OverflowError):
                try:
                    published_date = datetime.fromisoformat(date_text).date().isoformat()
                except ValueError:
                    published_date = None
        for node in item.findall("link") + item.findall("{*}link"):
            href = (node.text or node.attrib.get("href") or "").strip()
            if not href:
                continue
            absolute = normalise_url(urljoin(source_url, href))
            if not is_official_host(absolute):
                continue
            document_type, family, attachment = classify_url(absolute, title)
            links[absolute] = DiscoveredLink(
                url=absolute,
                label=title or absolute,
                language=infer_language(absolute, language),
                source_url=source_url,
                source_family=family if family != "official" else "news",
                document_type=document_type,
                official_host=True,
                is_attachment=attachment,
                published_date=published_date,
            )
    return sorted(links.values(), key=lambda item: item.url)
