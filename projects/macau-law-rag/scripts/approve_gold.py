from __future__ import annotations

"""Approve individual gold cases after a human has checked the official page.

This tool deliberately cannot approve a batch. The previous build promoted 125
corpus-derived cases in one command, which recorded a reviewer name for cases
noone had read, and every downstream metric inherited that fiction. Here each
approval names one case, carries the facts a human transcribed from the source
page, and refuses to run when that evidence is missing.

Usage:
    python scripts/approve_gold.py --case-id ps-hant-001 \
        --reviewed-by "Portfolio Reviewer" \
        --terms "三個工作日內" \
        --checked-url https://www.gov.mo/zh-hant/services/ps-1099/
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from macaugov_rag.formal_eval import FROZEN_GOLD_PATH, same_frozen_expectations
from macaugov_rag.manifest import corpus_version
from macaugov_rag.release_eval import valid_answer_terms
from macaugov_rag.store import load_documents


def write_review_copy(path: Path, original: bytes, records: list[dict]) -> None:
    raw = ("\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n").encode("utf-8")
    staged = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".gold-review-", suffix=".next", delete=False) as stream:
            staged = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != original:
            raise SystemExit("覆核副本已變更；請重新讀取當前進度後再執行。")
        os.replace(staged, path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Approve one gold case")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--gold", default="data/eval/gold.manual.jsonl")
    parser.add_argument("--case-id", required=True, help="exactly one case per invocation")
    parser.add_argument("--reviewed-by", required=True)
    parser.add_argument("--terms", action="append", default=[], help="fact transcribed from the official page; repeatable")
    parser.add_argument("--checked-url", required=True, help="official page the reviewer read")
    parser.add_argument("--abstain-reason", default=None, help="required when the case is unanswerable")
    parser.add_argument("--note", default="")
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    gold_path = (root / args.gold).resolve()
    frozen = (root / FROZEN_GOLD_PATH).resolve()
    if gold_path == frozen or (gold_path.is_file() and frozen.is_file() and gold_path.samefile(frozen)):
        raise SystemExit("不可寫入凍結題庫。請複製一份獨立的 gold.v2.reviewed.jsonl，再對副本簽核。")
    if not args.reviewed_by.strip() or not args.checked_url.strip():
        raise SystemExit("人工覆核者及核對網址均須填寫。本次沒有寫入簽核。")
    data = root / "data/processed/corpus.jsonl"
    original = gold_path.read_bytes()
    records = [json.loads(line) for line in original.decode("utf-8-sig").splitlines() if line.strip()]
    matches = [record for record in records if record.get("case_id") == args.case_id]
    if len(matches) != 1:
        raise SystemExit(f"expected exactly one case with id {args.case_id!r}, found {len(matches)}")
    record = matches[0]

    locked = []
    if frozen.is_file():
        baseline = [json.loads(line) for line in frozen.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        locked = [item for item in baseline if item.get("case_id") == args.case_id]
        if (len(locked) != 1 or any(record.get(key) != locked[0].get(key) for key in ("question", "language"))
                or not same_frozen_expectations(record, locked[0])):
            raise SystemExit("題目或證據與凍結題庫不同。本次沒有寫入簽核；請先記錄差異。")

    if record.get("answerable"):
        candidate_source = record.get("candidate_source_url")
        if candidate_source and args.checked_url != candidate_source:
            raise SystemExit("核對網址與候選題鎖定的原件不同。本次沒有寫入簽核；請先記錄來源差異。")
        if not valid_answer_terms(args.terms):
            raise SystemExit(
                "an answerable case needs at least one --terms value transcribed from the official page; "
                "without it the case cannot prove the system answered correctly"
            )
        record["expected_answer_terms"] = args.terms
        record["expected_abstain_reason"] = None
    else:
        if not args.abstain_reason or not args.abstain_reason.strip():
            raise SystemExit("應拒答題必須填寫已核對的拒答代碼。本次沒有寫入簽核。")
        if locked and args.abstain_reason != locked[0].get("expected_abstain_reason"):
            raise SystemExit("拒答代碼與凍結題庫不同。本次沒有寫入簽核；請先記錄差異。")
        record["expected_abstain_reason"] = args.abstain_reason
        record["expected_answer_terms"] = []

    version = corpus_version(data.with_name("manifest.json"), load_documents(data))
    if locked and (record.get("corpus_sha256") != version or locked[0].get("corpus_sha256") != version):
        raise SystemExit("候選題或覆核副本綁定其他語料版本。本次沒有寫入簽核。")

    record["review_status"] = "approved"
    record["reviewed_by"] = args.reviewed_by
    record["reviewed_at"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    record["source_url_checked"] = args.checked_url
    record["checked_on"] = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    record["corpus_sha256"] = version
    if args.note:
        record["notes"] = args.note

    write_review_copy(gold_path, original, records)
    print(
        json.dumps(
            {
                "approved": args.case_id,
                "reviewed_by": args.reviewed_by,
                "terms": record.get("expected_answer_terms"),
                "abstain_reason": record.get("expected_abstain_reason"),
                "source_checked": args.checked_url,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
