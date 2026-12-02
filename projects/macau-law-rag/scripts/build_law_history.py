"""Build a corpus-bound inventory of official amendment and publication evidence."""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from macaugov_rag.law_history import build_history_catalogue
from macaugov_rag.store import load_documents


def local_source_manifest(root: Path, saved_path: str) -> Path:
    # Older manifests store a full Windows path. Keep the snapshot identity,
    # and always verify its bytes inside the checkout being rebuilt.
    parts = PurePosixPath(saved_path.replace("\\", "/")).parts[-4:]
    if (len(parts) != 4 or parts[:2] != ("data", "raw")
            or parts[2] == ".." or parts[3] != "source_manifest.json"):
        raise ValueError("expected source_manifest.json under data/raw/<snapshot>")
    expected = root.joinpath(*parts)
    path = expected.resolve(strict=True)
    if path != expected:
        raise ValueError("source_manifest.json must be in the local snapshot directory")
    return path


def main():
    manifest_path = ROOT / "data/processed/manifest.json"
    original_manifest = manifest_path.read_bytes()
    manifest = json.loads(original_manifest)
    source_manifest = local_source_manifest(ROOT, manifest["source_manifest"])
    catalogue = build_history_catalogue(load_documents(ROOT / "data/processed/corpus.jsonl", project_root=ROOT),
        source_manifest, manifest["corpus_version"])
    catalogue["source_manifest"] = source_manifest.relative_to(ROOT).as_posix()
    catalogue["generated_at"] = datetime.now(UTC).isoformat()
    if manifest_path.read_bytes() != original_manifest:
        raise ValueError("corpus changed while building history catalogue; retry against new snapshot")
    path = ROOT / "data/processed/law_history_catalogue.json"
    staged = path.with_suffix(".json.next")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.{stamp}.bak"))
    staged.write_text(json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(staged, path)
    counts = catalogue["counts"]
    report = [
        "# 法律修廢與歷史版本證據盤點", "", f"盤點時間：{catalogue['generated_at']}。",
        f"語料版本：`{catalogue['corpus_version']}`。", "",
        f"- 官方快照：{counts['sources']}份；每份原始bytes、SHA-256及語料身分已比對。",
        f"- 官方資料表關係：{counts['relations']}條，類型：`{json.dumps(counts['relation_types'], ensure_ascii=False)}`。",
        f"- 含原始公報PDF連結：{counts['original_pdf_links']}份；含重新公布提示：{counts['republication_notices']}份。",
        f"- 官方處理前歷史文本連結：{counts['historical_text_links']}條。",
        f"- 有生效／時間適用候選原文：{counts['sources_with_commencement_passages']}份，尚未推斷有效期間。",
        f"- 明確日期規則：{counts['explicit_dated_commencement_rules']}條；未能解析或仍有條件的規則：{counts['unresolved_commencement_conditions']}條。明確日期不代表已確認所有條文或澳門適用期間。",
        f"- 法律關係找不到對應corpus來源：{counts['law_relations_missing_corpus_target']}條，須逐項核對。",
        "- 本盤點不判定歷史版本鏈已完成。已接入版本數以 manifest.json 的 article_versions 欄位及獨立版本覆核清單為準。", "",
        "原始PDF可能保留早期文字；現行HTML可能已被改寫。不能以公布日期或抓取日期推定正文適用期間。",
        "行政法規、法令、行政長官批示等只作修廢／重新公布的關係資料，不擴大問答語料範圍。", "",
        "逐筆關係、原始標籤、對象、網址、快照hash及候選生效原文見[data/processed/law_history_catalogue.json](../data/processed/law_history_catalogue.json)。", "",
    ]
    (ROOT / "docs/LAW_HISTORY_GAPS.md").write_text("\n".join(report), encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
