from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from macaugov_rag.law_coverage import audit_law_coverage

INVENTORY_PATH = Path("data/sources/law_inventory.json")
CORPUS_PATH = Path("data/processed/corpus.jsonl")
MANIFEST_PATH = Path("data/processed/manifest.json")
SOURCE_REGISTRY_PATH = Path("data/sources/law_rag_registry.json")
OUTPUT_PATH = Path("data/sources/law_coverage_audit.json")
REPORT_PATH = Path("docs/LAW_COVERAGE_GAPS.md")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_report(audit: dict[str, Any], corpus: list[dict[str, Any]], source_registry: list[dict[str, Any]], manifest: dict[str, Any]) -> str:
    counts = audit["counts"]
    non_law_documents = [document for document in corpus if document.get("document_type") != "law"]
    retrieval_eligible = [
        document for document in corpus
        if document.get("document_type") == "law" and document.get("retrieval_eligible", True)
    ]
    legacy_non_law_sources = [source for source in source_registry if source.get("document_type") != "law"]
    related = [
        result
        for result in audit["records"].values()
        if result["coverage_status"] == "amendments_only"
    ]
    lines = [
        "# 法源清單與目前語料覆蓋比對",
        "",
        f"檢查時間：{audit['checked_at']}。",
        f"Corpus 版本：`{manifest['corpus_version']}`。",
        "",
        "## 結果",
        "",
        f"- 官方清單項目：{sum(counts.values())}（本地法及《澳門基本法》、附件三全國性法律）。",
        f"- 找到同一法律文件快照：{counts['source_snapshot_present']} 項。這表示語料內有該項法律文件，不表示母法已整合為現行全文。",
        f"- 只有修改該法的文件：{counts['amendments_only']} 項。",
        f"- 語料未找到對應法律文件：{counts['not_found']} 項。",
        f"- 目前 corpus 文件：{len(corpus)} 份，其中法律 {sum(document.get('document_type') == 'law' for document in corpus)} 份，非法律 {len(non_law_documents)} 份。",
        f"- 可供檢索的法律正文：{len(retrieval_eligible)} 份；索引摘要／缺少條文標題者不會進入問答檢索。",
        "",
        "## 只有修法文件的母法",
        "",
    ]
    if related:
        for result in related:
            matched = ", ".join(result["matched_corpus_document_ids"])
            lines.append(f"- {result['title']}：只有 `{matched}`，缺少母法原文／合併本。")
    else:
        lines.append("- 無。")
    lines.extend(["", "## 範圍不符的既有來源", ""])
    if legacy_non_law_sources:
        for source in legacy_non_law_sources:
            lines.append(f"- `{source['source_id']}`：{source['title']}（`{source['document_type']}`）。此來源不在「只收錄法律」目標範圍內。")
    else:
        lines.append("- 無。")
    lines.extend(
        [
            "",
            "## 判定方式與限制",
            "",
            "以官方來源 URL、法律編號或完整名稱比對 corpus 中 `document_type=law` 的文件；若 corpus 文件標題明確寫明修改該母法，才列作「只有修法文件」。非法律文件不算法律覆蓋。",
            "本報告只核對文件是否在目前語料，不審核效力、修法是否已生效、條文整合正確性或歷史版本。索引有列而 corpus 無對應文件即列為未找到，不表示該法律目前有效或必須在任何情況下納入。",
            "逐筆狀態與相符文件 ID 見 [`law_coverage_audit.json`](../data/sources/law_coverage_audit.json)。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    corpus = read_jsonl(CORPUS_PATH)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    source_registry = json.loads(SOURCE_REGISTRY_PATH.read_text(encoding="utf-8"))
    audit = audit_law_coverage(inventory["records"], corpus)
    audit.update(
        {
            "schema_version": 1,
            "checked_at": datetime.now(UTC).isoformat(),
            "corpus_version": manifest["corpus_version"],
            "corpus_sha256": manifest["corpus_sha256"],
            "inventory_generated_at": inventory["generated_at"],
            "retrieval_eligible_document_count": sum(
                document.get("document_type") == "law" and document.get("retrieval_eligible", True)
                for document in corpus
            ),
            "metadata_only_document_count": sum(
                document.get("document_type") == "law" and not document.get("retrieval_eligible", True)
                for document in corpus
            ),
        }
    )
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(build_report(audit, corpus, source_registry, manifest), encoding="utf-8")
    print(json.dumps(audit["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
