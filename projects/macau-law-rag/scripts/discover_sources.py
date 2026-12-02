from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

from macaugov_rag.discovery import (
    discover_feed_links,
    discover_links,
    infer_language,
    normalise_url,
)


def fetch(url: str, timeout: int) -> tuple[str, str]:
    request = Request(url, headers={"User-Agent": "MacauGov-RAG-source-discovery/0.1 (+research)"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read()
        charset = response.headers.get_content_charset() or "utf-8"
        content_type = response.headers.get_content_type()
    return raw.decode(charset, errors="replace"), content_type


def source_id(url: str) -> str:
    parsed = url.replace("https://", "").replace("http://", "")
    safe = "".join(char if char.isalnum() else "-" for char in parsed.lower()).strip("-")
    return safe[:160]


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover official Macau government sources from curated directory pages")
    parser.add_argument("--registry", default="data/sources/discovery_registry.json")
    parser.add_argument("--output", default="data/sources/discovered_sources.json")
    parser.add_argument("--report", default="data/sources/discovery_report.json")
    parser.add_argument("--max-links-per-seed", type=int, default=500)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--request-interval", type=float, default=0.5)
    parser.add_argument("--law-pages", type=int, default=0, help="maximum law index pages to scan; 0 keeps the first page")
    parser.add_argument("--law-workers", type=int, default=1, help="parallel workers used only for law index pages; keep at 1 for the official law site")
    parser.add_argument("--law-start-page", type=int, default=2, help="first law index page to scan when resuming")
    parser.add_argument("--only-laws", action="store_true", help="scan only the main DSAJ law index")
    parser.add_argument("--resume", action="store_true", help="merge newly discovered URLs with the existing output inventory")
    args = parser.parse_args()

    seeds = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    if args.only_laws:
        seeds = [seed for seed in seeds if seed.get("source_id") == "dsaj-laws-cn"]
    candidates: dict[str, dict] = {}
    existing_output = Path(args.output)
    if args.resume and existing_output.exists():
        for item in json.loads(existing_output.read_text(encoding="utf-8")):
            candidates[item["url"]] = item
    seed_reports: list[dict[str, object]] = []
    for index, seed in enumerate(seeds):
        if index:
            time.sleep(max(0.0, args.request_interval))
        try:
            html, content_type = fetch(seed["url"], args.timeout)
            if "rss" in seed.get("source_family", "").lower() or "xml" in content_type or "rss" in seed["url"].lower():
                links = discover_feed_links(html, seed["url"], language=seed.get("language", infer_language(seed["url"])))
            else:
                links = discover_links(
                    html,
                    seed["url"],
                    language=seed.get("language", infer_language(seed["url"])),
                    source_family=seed.get("source_family", "official"),
                    include_external=seed.get("include_external", False),
                )
            scanned_law_pages = False
            failed_law_pages = []
            if seed.get("source_id") == "dsaj-laws-cn" and args.law_pages:
                page_links = [item.url for item in links if "?p=" in item.url]
                max_page = max([int(item.split("?p=")[-1]) for item in page_links if item.split("?p=")[-1].isdigit()] or [1])
                first_page = max(2, args.law_start_page)
                page_numbers = list(range(first_page, min(args.law_pages, max_page) + 1))

                base_law_url = seed["url"]
                law_language = seed.get("language", infer_language(base_law_url))

                def fetch_law_page(page_number: int, base_url: str = base_law_url, language: str = law_language):
                    page_url = f"{base_url.rstrip('/')}/?p={page_number}"
                    last_error = None
                    for attempt in range(2):
                        try:
                            time.sleep(max(0.0, args.request_interval))
                            page_html, _ = fetch(page_url, args.timeout)
                            return page_number, page_url, discover_links(
                                page_html,
                                page_url,
                                language=language,
                                source_family="law",
                            ), None
                        except Exception as exc:  # noqa: BLE001 - retry once, then continue through the index
                            last_error = str(exc)
                            if attempt == 0:
                                time.sleep(max(1.0, args.request_interval * 4))
                    return page_number, page_url, [], last_error

                with ThreadPoolExecutor(max_workers=max(1, args.law_workers)) as executor:
                    futures = [executor.submit(fetch_law_page, page_number) for page_number in page_numbers]
                    for future in as_completed(futures):
                        page_number, page_url, page_items, error = future.result()
                        if error:
                            failed_law_pages.append({"page": page_number, "url": page_url, "error": error})
                        else:
                            links.extend(page_items)
                scanned_law_pages = True
            if scanned_law_pages:
                links = list({item.url: item for item in links}.values())
            else:
                links = links[: args.max_links_per_seed]
            seed_reports.append({
                "source_id": seed["source_id"],
                "url": seed["url"],
                "status": "ok",
                "content_type": content_type,
                "discovered_count": len(links),
                "law_pages_failed": failed_law_pages,
            })
            for item in links:
                if item.url == normalise_url(seed["url"]):
                    continue
                record = {
                    "source_id": source_id(item.url),
                    "url": item.url,
                    "language": item.language,
                    "department": seed.get("department", "澳门特别行政区政府"),
                    "document_type": item.document_type,
                    "source_family": item.source_family,
                    "discovered_from": item.source_url,
                    "title_hint": item.label,
                    "official_host": item.official_host,
                }
                if item.is_attachment:
                    record.update({
                        "source_format": "pdf" if item.url.lower().split("?")[0].endswith(".pdf") else "html",
                        "file_url": item.url,
                    })
                prior = candidates.get(item.url, {})
                candidates[item.url] = {**prior, **record}
        except Exception as exc:  # noqa: BLE001 - report one failed seed and continue
            seed_reports.append({
                "source_id": seed.get("source_id", ""),
                "url": seed.get("url", ""),
                "status": "error",
                "error": str(exc),
            })

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(sorted(candidates.values(), key=lambda item: item["url"]), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "seed_count": len(seeds),
        "candidate_count": len(candidates),
        "official_candidate_count": sum(bool(item.get("official_host")) for item in candidates.values()),
        "host_count": len({__import__("urllib.parse", fromlist=["urlparse"]).urlparse(url).netloc for url in candidates}),
        "seeds": seed_reports,
    }
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
