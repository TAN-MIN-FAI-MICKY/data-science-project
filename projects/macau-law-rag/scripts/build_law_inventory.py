from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

BASE_URL = "https://www.bo.dsaj.gov.mo"
LAW_LIST_URL = f"{BASE_URL}/cn/legis/list/a/?d=46"
BASIC_LAW_URL = "https://bo.dsaj.gov.mo/bo/i/1999/leibasicacn/"
OUTPUT_PATH = Path("data/sources/law_inventory.json")
REPORT_PATH = Path("docs/LAW_SOURCE_INVENTORY.md")
class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self._href: str | None = None
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            self.links.append({"href": self._href, "text": " ".join(" ".join(self._parts).split())})
            self._href = None
            self._parts = []


class TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def fetch(url: str) -> str:
    request = Request(url, headers={"User-Agent": "MacauLawRAG-Inventory/1.0"})
    with urlopen(request, timeout=30) as response:
        raw = response.read()
        charset = response.headers.get_content_charset()
        if not charset:
            match = re.search(rb"charset\s*=\s*[\"']?([A-Za-z0-9_-]+)", raw[:4096], re.IGNORECASE)
            charset = match.group(1).decode("ascii") if match else "utf-8"
        return raw.decode(charset, errors="replace")


def parse_links(html: str) -> list[dict[str, str]]:
    parser = LinkParser()
    parser.feed(html)
    return parser.links


def parse_annex_iii(html: str) -> list[str]:
    parser = TextParser()
    parser.feed(html)
    text = re.sub(r"\s+", " ", " ".join(parser.parts))
    start_marker = "附件三 在澳門特別行政區實施的全國性法律"
    start = text.find(start_marker)
    end = text.find("中華人民共和國澳門特別行政區區旗圖案", start)
    if start < 0 or end < 0:
        raise ValueError("Could not identify the official Basic Law Annex III section")
    titles = re.findall(r"《[^》]+》", text[start:end])
    if not titles:
        raise ValueError("Official Basic Law Annex III contained no extracted law titles")
    return titles


def parse_annex_records(html: str) -> list[dict[str, object]]:
    """Keep the annex as inclusion evidence and the linked law as body evidence."""
    records = []
    links = parse_links(html)
    for index, title in enumerate(parse_annex_iii(html), 1):
        matches = {urljoin(BASIC_LAW_URL, link["href"]) for link in links if link["text"].strip() == title}
        if len(matches) != 1:
            raise ValueError(f"expected one official body link for {title}")
        source_url = matches.pop()
        parsed = urlparse(source_url)
        if parsed.scheme != "https" or parsed.hostname not in {"bo.dsaj.gov.mo", "www.bo.dsaj.gov.mo"}:
            raise ValueError("national law body link is outside official sources")
        heading = title.strip("《》")
        records.append({
            "record_id": f"national-law-{index:02d}", "scope": "national_law_in_macao",
            "title": title, "source_url": source_url, "index_url": BASIC_LAW_URL,
            "source_category": "Macao Basic Law Annex III", "legal_status": "unknown",
            "corpus_coverage": "unknown",
            "text_selection": {"heading": heading, "kind": "resolution" if heading.endswith("決議") else "articles"},
        })
    return records


def build() -> dict[str, object]:
    first_page = fetch(LAW_LIST_URL)
    basic_law_page = fetch(BASIC_LAW_URL)
    national_laws = parse_annex_records(basic_law_page)
    last_page = 1
    for link in parse_links(first_page):
        parsed = urlparse(link["href"])
        query = dict(part.split("=", 1) for part in parsed.query.split("&") if "=" in part)
        if query.get("d") == "46" and query.get("p", "").isdigit():
            last_page = max(last_page, int(query["p"]))
    page_numbers = set(range(1, last_page + 1))

    local_laws: dict[str, dict[str, str]] = {}
    page_counts: dict[str, int] = {}
    for page_number in sorted(page_numbers):
        url = f"{BASE_URL}/cn/legis/list/a/?p={page_number}&d=46"
        html = first_page if page_number == 1 else fetch(url)
        count = 0
        for link in parse_links(html):
            if not re.search(r"/cn/bo/a/link/\d+", link["href"]):
                continue
            title = link["text"].strip()
            if not title:
                continue
            official_url = urljoin(BASE_URL, link["href"])
            local_laws[official_url] = {
                "title": title,
                "source_url": official_url,
                "index_url": url,
                "source_category": "DSAJ Law index (d=46)",
                "legal_status": "unknown",
                "corpus_coverage": "unknown",
            }
            count += 1
        page_counts[str(page_number)] = count
        time.sleep(0.25)

    records = [
        {
            "record_id": f"macao-law-{index:04d}",
            "scope": "macao_local_law",
            **law,
        }
        for index, law in enumerate(
            sorted(local_laws.values(), key=lambda item: (item["title"], item["source_url"])),
            start=1,
        )
    ]
    records.insert(
        0,
        {
            "record_id": "macao-basic-law",
            "scope": "macao_local_law",
            "title": "《中華人民共和國澳門特別行政區基本法》",
            "source_url": BASIC_LAW_URL,
            "index_url": f"{BASE_URL}/cn/legis/?tab=d",
            "source_category": "Basic Law and related materials portal",
            "legal_status": "unknown",
            "corpus_coverage": "unknown",
        },
    )
    records.extend(national_laws)

    return {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "scope": "DSAJ-published formal law index entries and national laws listed in Macao Basic Law Annex III",
        "limitations": [
            "An index entry proves that the item appears in the official index; it does not prove current force, applicability, or completeness of amendments.",
            "The Macao Basic Law is listed separately because it is published through a dedicated portal rather than the d=46 ordinary-law index.",
            "Pre-handover entries remain unreviewed for adoption, repeal, replacement, and present applicability.",
            "Corpus coverage is not established by this catalogue and is therefore unknown per record.",
            "National-law records are extracted from Annex III on the official Macao Basic Law page at generation time; later additions or amendments require review of the legal effect and local implementation.",
        ],
        "sources": [
            {
                "source_id": "dsaj-law-category-46",
                "url": LAW_LIST_URL,
                "title": "法例索引：法律",
                "retrieved_at": datetime.now(UTC).isoformat(),
                "pages_scanned": sorted(page_numbers),
                "records_per_page": page_counts,
            },
            {
                "source_id": "macao-basic-law-annex-iii",
            "url": BASIC_LAW_URL,
                "title": "《澳門基本法》附件三：在澳門特別行政區實施的全國性法律",
            "retrieved_at": datetime.now(UTC).isoformat(),
            },
        ],
        "counts": {
            "macao_local_law_index_entries": len(local_laws),
            "national_laws_in_annex_iii": len(national_laws),
            "all_records": len(records),
        },
        "records": records,
    }


def render_report(inventory: dict[str, object]) -> str:
    counts = inventory["counts"]
    sources = inventory["sources"]
    lines = [
        "# 官方法源盤點清單",
        "",
        f"盤點時間：{inventory['generated_at']}。",
        "",
        "## 盤點結果",
        "",
        f"- 澳門法務局官方「法律」分類索引：{counts['macao_local_law_index_entries']} 筆；另列《澳門基本法》1 項。",
        f"- 《澳門基本法》附件三所列全國性法律：{counts['national_laws_in_annex_iii']} 項。",
        "- 清單不等於現行有效法律全集；法律效力、修廢沿革、回歸前法律是否仍適用及語料涵蓋均尚未逐筆審核。",
        "- 因無逐筆核實，所有項目的 `legal_status` 和 `corpus_coverage` 均記為 `unknown`。",
        "",
        "## 官方入口與範圍",
        "",
        f"- [法務局法律分類索引]({sources[0]['url']})：逐頁收集官方分類為「法律」的條目。索引同時含回歸前的法律編號；列入索引不代表現行有效。",
        f"- [澳門基本法及附件三]({sources[1]['url']})：依附件三列出在澳門實施的全國性法律。",
        "- 法務局另有「特區成立前法例」入口，但它是歷史法規入口，不能直接當作回歸前仍適用法律清單；需核對第1/1999號法律、本地後續修改／廢止及各法規生效條文。",
        "- 《澳門基本法》以專頁另行登錄，不在普通《法律》分類索引逐筆清單內；已作為本地法律獨立列入機器資料。",
        "",
        "## 全國性法律（附件三）",
        "",
        "| 項次 | 法律名稱 | 效力狀態 | 語料收錄狀態 |",
        "|---:|---|---|---|",
    ]
    national_records = [record for record in inventory["records"] if record["scope"] == "national_law_in_macao"]
    for index, record in enumerate(national_records, start=1):
        lines.append(f"| {index} | [{record['title']}]({record['source_url']}) | 未核實 | 未核實 |")
    lines.extend(
        [
            "",
            "## 澳門本地《法律》逐筆清單",
            "",
            "逐筆名稱、官方公報頁、索引頁及待核狀態見 [`law_inventory.json`](../data/sources/law_inventory.json) 的 `records`（`scope=macao_local_law`）。",
            "該 JSON 保留每筆官方索引連結，方便後續逐項核對原文、公布／生效日期、修法鏈、廢止狀態、歷史版本和目前 corpus 是否收錄。",
            "",
            "## 明確缺口",
            "",
            "- 這是官方索引盤點，不是法律專業人員簽核的法律效力清單。",
            "- 尚未將修正法律合併成現行全文，也未建出每條法律的歷史有效期間。",
            "- 附件三逐項列出的是《澳門基本法》所載清單；後續是否有增減，仍需逐份查對全國人大常委會決定及澳門公報公告。",
            "- 尚未確認每筆索引資料與現有語料逐筆對應；不得以此清單宣稱 RAG 已收錄全部法律。",
            "",
            "## 機器可讀欄位",
            "",
            "每筆資料有範圍、名稱、官方來源、來源分類、法律狀態及語料涵蓋狀態。未知欄位保持 `unknown`，不由公布年或索引分類推斷效力。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    try:
        inventory = build()
    except (OSError, URLError, TimeoutError) as exc:
        raise SystemExit(f"Official source retrieval failed; no inventory files were written: {exc}") from exc
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render_report(inventory), encoding="utf-8")
    print(json.dumps(inventory["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
