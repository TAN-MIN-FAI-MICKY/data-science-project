from __future__ import annotations

import argparse

from macaugov_rag.ingest import crawl_registry


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch registered Macau government HTML sources")
    parser.add_argument("--registry", default="data/sources/registry.json")
    parser.add_argument("--raw-dir", default="data/raw/html")
    parser.add_argument("--output", default="data/processed/documents.jsonl")
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--max-services-per-language", type=int, default=0,
                        help="also fetch up to N linked service-detail pages per language, following directory pagination")
    parser.add_argument("--request-interval", type=float, default=0.3,
                        help="seconds between requests")
    args = parser.parse_args()
    count = crawl_registry(
        args.registry,
        args.raw_dir,
        args.output,
        timeout=args.timeout,
        max_services_per_language=args.max_services_per_language,
        request_interval=args.request_interval,
    )
    print(f"wrote {count} documents to {args.output}")


if __name__ == "__main__":
    main()
