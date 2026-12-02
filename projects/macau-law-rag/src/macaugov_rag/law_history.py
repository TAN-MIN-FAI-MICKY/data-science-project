"""Official relationship evidence; observation snapshots are not legal versions."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from .articles import article_spans
from .ingest import decode_html_snapshot
from .legal_time import extract_commencement_rules
from .manifest import corpus_sha256
from .models import Document

_OFFICIAL_HOSTS = {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo", "images.bo.dsaj.gov.mo"}
_RELATIONS = {
    "已更改": "amended_by", "被修改": "amended_by", "已修改": "amended_by",
    "更改": "amends", "修改": "amends", "廢止": "repeals", "被廢止": "repealed_by",
    "已更正": "corrected_by", "更正": "corrects", "相關法規": "related",
    "重新公布": "republished_by", "重新公佈": "republished_by",
    "不生效": "declared_ineffective_by",
    "部份被廢止": "partially_repealed_by", "部分被廢止": "partially_repealed_by",
    "經適應化處理": "adapted_by",
}
_LAW_NUMBER = re.compile(r"第\s*(\d{1,4}/\d{2,4}(?:/M)?)\s*號法律", re.IGNORECASE)
# The Gazette text identifies this instrument as enacted by Portugal's Assembly.
_REVIEWED_EXTERNAL_STATUTES = {
    ("/cn/bo/a/link/10253", "13/90"): "portuguese_republic_assembly_statute",
}


def _clean(parts: list[str]) -> str:
    return " ".join(" ".join(parts).split())


def _official_url(href: str, base_url: str) -> str:
    url = urljoin(base_url, href)
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or parsed.hostname not in _OFFICIAL_HOSTS:
        raise ValueError("legal history link is outside official sources")
    return url


def _target(title: str, href: str, base_url: str) -> dict:
    match = _LAW_NUMBER.fullmatch(title.strip())
    url = _official_url(href, base_url)
    number = match.group(1) if match else None
    basis = _REVIEWED_EXTERNAL_STATUTES.get((urlparse(url).path, number))
    return {
        "target_title": title, "target_url": url, "target_law_number": number,
        "target_in_law_scope": False if basis else (
            True if match else (False if re.search(r"號(?:行政|法令|批示)", title) else None)
        ),
        **({"target_scope_basis": basis} if basis else {}),
    }


class _HistoryParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.relation_depth = 0
        self.cell = 0
        self.label: list[str] = []
        self.row_targets: list[dict] = []
        self.li_parts: list[str] | None = None
        self.li_targets: list[dict] = []
        self.heading_parts: list[str] | None = None
        self.heading_targets: list[dict] = []
        self.anchor: dict | None = None
        self.relations: list[dict] = []
        self.pdf_links: list[dict] = []
        self.notices: list[dict] = []
        self.historical_links: list[dict] = []
        self.labels: set[str] = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if self.relation_depth:
                self.relation_depth += 1
            elif "ficha" in (attrs.get("class") or "").split():
                self.relation_depth = 1
        if tag == "tr" and self.relation_depth:
            self.cell, self.label, self.row_targets = 0, [], []
        if tag == "td" and self.relation_depth:
            self.cell += 1
        if tag == "li" and self.relation_depth:
            self.li_parts, self.li_targets = [], []
        if tag == "h3":
            self.heading_parts, self.heading_targets = [], []
        if tag == "a" and attrs.get("href"):
            self.anchor = {"href": attrs["href"], "parts": []}

    def handle_data(self, data):
        if self.relation_depth and self.cell == 1:
            self.label.append(data)
        if self.li_parts is not None:
            self.li_parts.append(data)
        if self.heading_parts is not None:
            self.heading_parts.append(data)
        if self.anchor is not None:
            self.anchor["parts"].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor is not None:
            anchor, self.anchor = self.anchor, None
            title = _clean(anchor["parts"])
            href = anchor["href"]
            if self.relation_depth and "處理前文本" in title:
                self.historical_links.append({"url": _official_url(href, self.base_url), "label": title})
            if (urlparse(href).path.lower().endswith(".pdf")
                    and urlparse(urljoin(self.base_url, href)).hostname in _OFFICIAL_HOSTS):
                role = "original_publication" if "公報" in title and "原始" in title else "unclassified_official_pdf"
                self.pdf_links.append({"url": _official_url(href, self.base_url), "label": title, "role": role})
            if self.relation_depth and self.cell > 1 and title:
                target = {"title": title, "href": href, "evidence": title}
                self.row_targets.append(target)
                if self.li_parts is not None:
                    self.li_targets.append(target)
            if self.heading_parts is not None and title:
                self.heading_targets.append({"title": title, "href": href})
        if tag == "li" and self.li_parts is not None:
            evidence = _clean(self.li_parts)
            for target in self.li_targets:
                target["evidence"] = evidence
            self.li_parts, self.li_targets = None, []
        if tag == "tr" and self.relation_depth:
            label = re.sub(r"[\s:：]", "", _clean(self.label))
            self.labels.add(label)
            relation = _RELATIONS.get(label)
            if relation:
                for target in self.row_targets:
                    self.relations.append({
                        **_target(target["title"], target["href"], self.base_url),
                        "official_relation_label": label, "relation": relation,
                        "evidence": target["evidence"],
                    })
            self.cell = 0
        if tag == "table" and self.relation_depth:
            self.relation_depth -= 1
        if tag == "h3" and self.heading_parts is not None:
            evidence = _clean(self.heading_parts)
            if "本法規" in evidence and any(word in evidence for word in ("重新公布", "重新公佈")):
                for target in self.heading_targets:
                    self.notices.append({**_target(target["title"], target["href"], self.base_url), "evidence": evidence})
            self.heading_parts, self.heading_targets = None, []


def parse_history_links(html: str, source_url: str) -> dict:
    parser = _HistoryParser(source_url)
    parser.feed(html)
    if parser.relation_depth:
        raise ValueError("official legal relationship table has no closing boundary")
    # Identical anchors can occur twice in a metadata row; retain one evidence item.
    relations = list({(item["relation"], item["target_url"], item["target_title"]): item
                      for item in parser.relations}.values())
    pdfs = {}
    for item in parser.pdf_links:
        if item["url"] not in pdfs or item["role"] == "original_publication":
            pdfs[item["url"]] = item
    return {
        "version_chain_status": "unreviewed", "relations": relations,
        "pdf_links": list(pdfs.values()),
        "republication_notices": parser.notices,
        "historical_text_links": parser.historical_links,
        "metadata_relation_labels": sorted(parser.labels - {""}),
    }


def quoted_article_changes(text: str) -> set[int | str]:
    """Read only complete quoted replacement blocks, not incidental body citations."""
    result = set()
    for start in re.finditer(r'(?m)^[“「][ \t\r\n]*(?=第\s*[0-9〇零一二兩三四五六七八九十百千]+)', text):
        opening = text[start.start()]
        closing = "”" if opening == "“" else "」"
        depth = 1
        end = start.end()
        while end < len(text) and depth:
            if text[end] == opening:
                depth += 1
            elif text[end] == closing:
                depth -= 1
            end += 1
        if depth:
            raise ValueError("quoted legal replacement has no closing boundary")
        block = text[start.end():end - 1]
        for span in article_spans(block):
            from .articles import section_article_number

            number = section_article_number(span.section)
            if number is not None:
                result.add(number)
    return result


def build_history_catalogue(documents: list[Document], source_manifest_path: Path, corpus_version: str) -> dict:
    """Bind relationship observations to verified source bytes and parsed corpus."""
    digest = corpus_sha256(documents)
    if corpus_version != f"sha256-{digest[:16]}":
        raise ValueError("history catalogue corpus version mismatch")
    raw_root = source_manifest_path.resolve().parent
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    sources = source_manifest["sources"]
    if source_manifest["source_count"] != len(sources) or len(sources) != len(documents):
        raise ValueError("history catalogue source count mismatch")
    by_id = {document.document_id: document for document in documents}
    if len(by_id) != len(documents) or len({item["source_id"] for item in sources}) != len(sources):
        raise ValueError("history catalogue duplicate source identity")
    by_number = {}
    for document in documents:
        number = _LAW_NUMBER.search(document.title)
        if number:
            by_number.setdefault(number.group(1), []).append(document.document_id)
    records = []
    for source in sources:
        document = by_id.get(source["source_id"])
        if document is None:
            raise ValueError("history catalogue source identity mismatch")
        raw_path = (raw_root / source["snapshot_file"]).resolve()
        if not raw_path.is_relative_to(raw_root):
            raise ValueError("history source escapes official snapshot directory")
        raw = raw_path.read_bytes()
        sha256 = hashlib.sha256(raw).hexdigest()
        expected_scan = ({"source_url": document.source_url, "source_sha256": document.content_hash}
                         if document.scan_review else None)
        if (sha256 != source["sha256"] or len(raw) != source["bytes"]
                or source.get("reviewed_scan") != expected_scan
                or (not expected_scan and sha256 != document.content_hash)):
            raise ValueError(f"history source integrity mismatch: {document.document_id}")
        html, _ = decode_html_snapshot(raw)
        page_url = source["url"] if expected_scan else document.source_url
        parsed = parse_history_links(html, page_url)
        if expected_scan and not any(item["role"] == "original_publication" and item["url"] == document.source_url
                                     for item in parsed["pdf_links"]):
            raise ValueError(f"history original scan link mismatch: {document.document_id}")
        for relation in parsed["relations"]:
            relation["target_corpus_document_ids"] = ([] if relation.get("target_scope_basis") else
                                                     by_number.get(relation["target_law_number"], []))
        passages = []
        commencement_rules = []
        own_number = _LAW_NUMBER.search(document.title)
        scope = source.get("scope", "unverified")
        for span in article_spans(document.text):
            text = document.text[span.start:span.end].strip()
            if any(term in text[:90] for term in ("生效", "產生效力", "時間上的適用")):
                passages.append({"section": span.section, "text": text})
                for rule in extract_commencement_rules(text, document.published_date,
                        own_number.group(1) if own_number else None, scope=scope):
                    commencement_rules.append({"source_section": span.section, **rule})
        records.append({
            "document_id": document.document_id, "title": document.title,
            "source_url": page_url, "raw_sha256": sha256,
            **({"reviewed_scan": expected_scan} if expected_scan else {}),
            "snapshot_file": source["snapshot_file"], "published_date": str(document.published_date) if document.published_date else None,
            "observed_status": source["status"] if expected_scan else document.status,
            "source_checked_at": document.crawl_time.isoformat(),
            "scope": scope, "commencement_passages": passages,
            "commencement_rules": commencement_rules, **parsed,
        })
    relations = [item for record in records for item in record["relations"]]
    return {
        "schema_version": 1, "corpus_version": corpus_version, "corpus_sha256": digest,
        "source_manifest": str(source_manifest_path.resolve()),
        "counts": {
            "sources": len(records), "relations": len(relations),
            "relation_types": dict(Counter(item["relation"] for item in relations)),
            "original_pdf_links": sum(any(item["role"] == "original_publication" for item in record["pdf_links"]) for record in records),
            "republication_notices": sum(bool(record["republication_notices"]) for record in records),
            "historical_text_links": sum(len(record["historical_text_links"]) for record in records),
            "sources_with_commencement_passages": sum(bool(record["commencement_passages"]) for record in records),
            "explicit_dated_commencement_rules": sum(bool(rule["effective_from"]) for record in records for rule in record["commencement_rules"]),
            "unresolved_commencement_conditions": sum(rule["effective_from"] is None for record in records for rule in record["commencement_rules"]),
            "law_relations_missing_corpus_target": sum(item["target_in_law_scope"] is True and not item["target_corpus_document_ids"] for item in relations),
            "verified_version_chains": 0,
        },
        "limitations": [
            "Official relationship labels are evidence of recorded links, not verified effective-date intervals.",
            "Links to decrees or administrative instruments remain relationship metadata, not additional answer corpus content.",
            "Original PDFs may preserve earlier text; extraction, amendments and legal applicability must be verified before use.",
        ],
        "records": records,
    }
