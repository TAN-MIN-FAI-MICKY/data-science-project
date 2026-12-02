from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from macaugov_rag.law_corpus import refresh_project_corpus, rollback_project_corpus


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download registered Macau official legal sources and publish a versioned local corpus"
    )
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--request-interval", type=float, default=0.3)
    parser.add_argument("--rollback", action="store_true", help="restore the newest matching timestamped backup pair")
    parser.add_argument("--failure-file", type=Path, help="write source identity and stage on download/parse failure")
    args = parser.parse_args()
    if args.rollback:
        manifest = rollback_project_corpus(args.project_root)
    else:
        def show_progress(current: int, total: int, title: str) -> None:
            print(f"[{current}/{total}] {title}", flush=True)

        def save_source_failure(failure: dict) -> None:
            args.failure_file.write_text(json.dumps(failure, ensure_ascii=False) + "\n", encoding="utf-8")

        manifest = refresh_project_corpus(
            args.project_root,
            progress_callback=show_progress,
            source_failure_callback=save_source_failure if args.failure_file else None,
            request_interval=args.request_interval,
        )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
