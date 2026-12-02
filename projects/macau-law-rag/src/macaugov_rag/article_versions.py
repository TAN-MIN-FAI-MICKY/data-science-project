"""Evidence-backed article intervals, distinct from crawl snapshot ordering."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date
from itertools import pairwise
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .articles import (
    ArticleNumber,
    article_spans,
    extract_article_text,
    section_article_number,
)
from .historical_pdf import extract_pdf_article
from .legal_time import QueryPeriod
from .models import Document

_OMITTED_TEXT = re.compile(r"[〔【\[]\s*[.⋯…]+\s*[〕】\]]|\.{4,}")
_OFFICIAL_HOSTS = {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo", "images.bo.dsaj.gov.mo"}


class VersionRecipeMismatch(ValueError):
    """Downloaded official evidence differs from the reviewed version rules."""


class ArticleVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    law_document_id: str
    article_number: ArticleNumber
    section: str
    text: str = Field(min_length=8)
    effective_from: date
    effective_until: date | None
    verified_through: date
    source_url: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_pages: list[int] = Field(default_factory=list)
    evidence_urls: list[str] = Field(min_length=1)
    applicability_notes: list[str] = Field(default_factory=list)
    # A publication-only row uses the internal interval to choose a Gazette copy.
    # That interval must never escape as a legal-effect date.
    publication_text_only: bool = False

    @model_validator(mode="after")
    def validate_evidence(self):
        if section_article_number(self.section) != self.article_number:
            raise ValueError("article version section identity mismatch")
        if not self.text.startswith(self.section):
            raise ValueError("article version text must retain source article heading")
        if not self.publication_text_only and (_OMITTED_TEXT.search(self.text) or re.search(r"（原第|\(原第", self.text)):
            raise ValueError("article version is incomplete: placeholder or renumbering reference")
        if self.publication_text_only and (not self.source_pages or not _OMITTED_TEXT.search(self.text)
                                           or not self.applicability_notes):
            raise ValueError("publication-only evidence requires the original PDF, omissions and scope notes")
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValueError("article effective interval is empty")
        if self.verified_through < self.effective_from:
            raise ValueError("article version begins after verified horizon")
        if any(urlparse(url).scheme != "https" or urlparse(url).hostname not in _OFFICIAL_HOSTS
               or urlparse(url).username or urlparse(url).password
               for url in [self.source_url, *self.evidence_urls]):
            raise ValueError("article version requires official HTTPS evidence")
        return self


class ArticleVersionIndex:
    def __init__(self, versions: list[ArticleVersion]):
        self.versions = versions
        self.by_article: dict[tuple[str, ArticleNumber], list[ArticleVersion]] = {}
        for version in versions:
            self.by_article.setdefault((version.law_document_id, version.article_number), []).append(version)
        for entries in self.by_article.values():
            entries.sort(key=lambda item: item.effective_from)
            for previous, current in pairwise(entries):
                if previous.effective_until is None or previous.effective_until > current.effective_from:
                    raise ValueError("overlapping legal article versions")

    def select(self, document_id: str, number: ArticleNumber, period: QueryPeriod,
               *, allow_publication_text: bool = False) -> ArticleVersion:
        entries = self.by_article.get((document_id, number), [])
        intersecting = [item for item in entries if item.effective_from <= period.end
                        and (item.effective_until is None or item.effective_until > period.start)]
        if not allow_publication_text:
            intersecting = [item for item in intersecting if not item.publication_text_only]
        if len(intersecting) > 1:
            raise ValueError("query period crosses multiple article versions; specify a date at the boundary")
        if not intersecting:
            raise ValueError("no verified article version for requested date")
        item = intersecting[0]
        if (item.effective_from > period.start or item.verified_through < period.end
                or (item.effective_until is not None and item.effective_until <= period.end)):
            raise ValueError("requested period is not fully covered by a verified article version")
        return item


def load_article_versions(path: Path, project_root: Path, corpus_version: str,
                          *, expected_sha256: str) -> ArticleVersionIndex:
    """Fail closed on stale bindings or modified source evidence, including path escapes."""
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ValueError("article version bundle integrity mismatch")
    bundle = json.loads(payload)
    if bundle.get("schema_version") != 1 or bundle.get("corpus_version") != corpus_version:
        raise ValueError("article version bundle corpus/schema mismatch; rebuild version evidence")
    root = project_root.resolve()
    source_keys = set()
    evidence_urls = set()
    for source in bundle["sources"]:
        raw = (root / source["path"]).resolve()
        if not raw.is_relative_to(root) or hashlib.sha256(raw.read_bytes()).hexdigest() != source["sha256"]:
            raise ValueError("article version source integrity mismatch")
        source_keys.add((source["url"], source["sha256"]))
        evidence_urls.add(source["url"])
    versions = [ArticleVersion.model_validate(item) for item in bundle["versions"]]
    for version in versions:
        if ((version.source_url, version.source_sha256) not in source_keys
                or not set(version.evidence_urls) <= evidence_urls):
            raise ValueError("article version references an unverified source")
    return ArticleVersionIndex(versions)


def _assemble_reviewed_dismissal_2015(base: str, amendment: str, expected_sha256: str) -> str:
    """Copy only changes and retained paragraphs established by the 2015 Gazette."""
    quoted = re.findall(r'(?ms)^“(第七十條\n[^”]+)”', amendment)
    if len(quoted) != 1:
        raise ValueError("reviewed article 70 replacement is missing or ambiguous")

    def separate(text: str, sequence: str) -> tuple[str, dict[str, str]]:
        parts = re.split(r"(?m)^([一二三四五六七])、", text)
        if parts[1::2] != list(sequence):
            raise ValueError("reviewed article 70 paragraph structure changed")
        return parts[0].rstrip(), dict(zip(parts[1::2], (p.strip() for p in parts[2::2]), strict=True))

    head, original = separate(base, "一二三四五六")
    amend_head, changes = separate(quoted[0], "一二三四五六七")
    unchanged_first = "......" + "".join(f"（{n}）......" for n in "一二三四五六七八")
    directives = [re.sub(r"\s", "", changes[n]) for n in "一二三六七"]
    if head != amend_head or directives != [unchanged_first, "......", "......", "（原第五款）", "（原第六款）"]:
        raise ValueError("reviewed article 70 amendment directives changed")
    paragraphs = [original[n] for n in "一二三"] + [changes[n] for n in "四五"] + [original[n] for n in "五六"]
    text = head + "\n" + "\n".join(f"{n}、{p}" for n, p in zip("一二三四五六七", paragraphs, strict=True))
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected_sha256:
        raise ValueError("assembled article does not match reviewed text")
    return text


def build_article_version_bundle(documents: list[Document], recipe: dict,
                                 project_root: Path, corpus_version: str) -> dict:
    """Replay reviewed selections, including the explicitly checked 2015 article assembly.

    The recipe records an AI source review, not professional legal certification.
    Any change to a reviewed dependency requires another source review.
    """
    if recipe.get("schema_version") != 1 or recipe.get("review_method") != "ai_source_review":
        raise ValueError("article version recipe has not recorded its review method")
    root = project_root.resolve()
    by_id = {document.document_id: document for document in documents}
    raw_sources = {}
    for key, source in recipe["sources"].items():
        path = (root / source["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("article version source integrity path escape")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != source["sha256"]:
            raise ValueError("article version source integrity mismatch")
        if source.get("document_id"):
            document = by_id.get(source["document_id"])
            if document is None or document.content_hash != source["document_content_hash"]:
                raise VersionRecipeMismatch("reviewed document integrity changed; review version recipe")
        raw_sources[key] = raw
    versions = []
    dependency_dates = [by_id[source["document_id"]].crawl_time.astimezone(ZoneInfo("Asia/Macau")).date()
                        for source in recipe["sources"].values() if source.get("document_id")]
    checked_through = min(dependency_dates) if dependency_dates else None
    for entry in recipe["versions"]:
        source = recipe["sources"][entry["text_source"]]
        number = entry["article_number"]
        if assembly := entry.get("assembly"):
            base_key = assembly["base_source"]
            if (assembly["method"] != "labor_article_70_2015" or number != 70
                    or entry["law_document_id"] != "macao-law-0647"
                    or not {base_key, entry["text_source"]} <= set(entry["evidence_sources"])):
                raise ValueError("unsupported or unbound reviewed version assembly")
            base = extract_pdf_article(raw_sources[base_key], number, column=recipe["sources"][base_key]["column"])
            text = _assemble_reviewed_dismissal_2015(base.text, by_id[source["document_id"]].text,
                                                    assembly["text_sha256"])
            pages = []  # Citation source is the amending HTML; base PDF pages are in the evidence note.
        elif source.get("document_id"):
            document = by_id[source["document_id"]]
            text = extract_article_text(document, number)
            pages = []
        else:
            article = extract_pdf_article(raw_sources[entry["text_source"]], number, column=source["column"])
            text, pages = article.text, list(article.source_pages)
        if not text:
            raise ValueError("reviewed article source has no complete article")
        spans = article_spans(text)
        if not spans or len(spans) != 1:
            raise ValueError("version source contains ambiguous article boundaries")
        for check in entry.get("evidence_checks", []):
            evidence_source = recipe["sources"][check["source"]]
            evidence_doc = by_id[evidence_source["document_id"]]
            evidence = extract_article_text(evidence_doc, check["section"])
            if not evidence or re.sub(r"\s", "", check["contains"]) not in re.sub(r"\s", "", evidence):
                raise ValueError("reviewed commencement or scope evidence changed")
        version = ArticleVersion(
            law_document_id=entry["law_document_id"], article_number=number,
            section=spans[0].section, text=text,
            effective_from=entry["effective_from"], effective_until=entry["effective_until"],
            verified_through=max(date.fromisoformat(entry["verified_through"]), checked_through)
            if checked_through else entry["verified_through"], source_url=source["url"],
            source_sha256=source["sha256"], source_pages=pages,
            evidence_urls=[recipe["sources"][key]["url"] for key in entry["evidence_sources"]],
            applicability_notes=entry.get("applicability_notes", []),
            publication_text_only=entry.get("publication_text_only", False),
        )
        versions.append(version)
    ArticleVersionIndex(versions)
    return {"schema_version": 1, "corpus_version": corpus_version,
            "review_method": "ai_source_review", "legal_effect_review": "not_professionally_reviewed",
            "sources": list(recipe["sources"].values()),
            "versions": [version.model_dump(mode="json", exclude=set() if version.publication_text_only
                                            else {"publication_text_only"}) for version in versions]}


def prepare_article_version_artifact(project_root: Path, documents: list[Document],
                                     corpus_version: str) -> dict | None:
    """Prepare immutable evidence before publishing the corpus/manifest pair."""
    root = project_root.resolve()
    recipe_path = root / "data/sources/article_version_rules.json"
    if not recipe_path.exists():
        return None
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    try:
        bundle = build_article_version_bundle(documents, recipe, root, corpus_version)
    except VersionRecipeMismatch:
        return {"status": "needs_review", "version_count": 0,
                "document_ids": sorted({entry["law_document_id"] for entry in recipe["versions"]}),
                "reason": "official version dependency changed; date intervals require renewed source review"}
    payload = (json.dumps(bundle, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    path = root / f"data/processed/article_versions/{digest}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError("content-addressed version artifact integrity mismatch")
    else:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".next", delete=False) as temporary:
            temporary.write(payload)
            staged = Path(temporary.name)
        try:
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    return {"path": path.relative_to(root).as_posix(), "sha256": digest,
            "version_count": len(bundle["versions"]), "status": "ready",
            "article_chain_count": len({(v["law_document_id"], v["article_number"]) for v in bundle["versions"]})}
