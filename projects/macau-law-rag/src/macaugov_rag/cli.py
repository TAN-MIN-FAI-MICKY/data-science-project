from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .offline import build_offline_runtime


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Run an offline MacauGov-RAG baseline query")
    parser.add_argument("question")
    parser.add_argument("--language", choices=["zh-hant", "zh-hans", "en"])
    parser.add_argument("--data", help="JSONL document corpus (defaults to collected data, then local samples)")
    parser.add_argument("--json", action="store_true", help="print the structured JSON result")
    parser.add_argument(
        "--retriever",
        choices=["keyword", "bm25", "tfidf", "hybrid"],
        default="hybrid",
        help="local-only retriever; defaults to hybrid",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    try:
        runtime = build_offline_runtime(
            root,
            data_path=args.data,
            retriever_name=args.retriever,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    result = runtime.service.answer(args.question, language=args.language)
    if args.json:
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return

    if result.abstained:
        print(result.answer)
    else:
        for citation in result.citations:
            print(f"法律：{citation.title}")
            print(f"條號：{citation.section or '未識別'}")
            status_label = {
                "active": "已核實為有效",
                "expired": "已核實為失效",
                "superseded": "已被新版本取代",
                "declared_ineffective": "官方確認不生效（歷史效力另行核實）",
                "unknown": "未核實",
            }[citation.legal_status]
            print(f"法律效力狀態：{status_label}")
            if citation.status_evidence:
                print(f"狀態依據：{citation.status_evidence}")
            if citation.effective_from:
                until = citation.effective_until.isoformat() if citation.effective_until else "未有已核實終止日期"
                print(f"文字版本適用期間：{citation.effective_from.isoformat()} 起，至 {until}（終止日不含）")
                print(f"版本核對截至：{citation.version_verified_through}")
            print("法條原文：" if citation.complete_article else "法條原文摘錄：")
            print(citation.snippet)
            print(f"來源：{citation.source_url}")
            if citation.source_pages:
                print("原始 PDF 頁碼：" + "、".join(map(str, citation.source_pages)))
            for note in citation.version_applicability_notes:
                print(f"時間適用條件：{note}")
            for url in citation.version_evidence_urls:
                print(f"版本依據：{url}")
            print()
    checked_at = result.source_checked_at.isoformat() if result.source_checked_at else "未知"
    changed_at = result.legal_content_last_changed_at.isoformat() if result.legal_content_last_changed_at else "未核實"
    print(f"語料版本：{result.corpus_version}")
    print(f"檢索模式：{result.retrieval_method}")
    print(f"來源最後檢查時間：{checked_at}")
    print(f"法律內容最後變更時間：{changed_at}")


if __name__ == "__main__":
    main()
