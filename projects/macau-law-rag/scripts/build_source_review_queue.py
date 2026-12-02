"""List evidence to review for sources excluded from text retrieval."""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter

from build_law_history import ROOT, local_source_manifest

from macaugov_rag.law_history import build_history_catalogue
from macaugov_rag.store import load_documents


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render() -> str:
    manifest_path = ROOT / 'data/processed/manifest.json'
    corpus_path = ROOT / 'data/processed/corpus.jsonl'
    manifest = json.loads(manifest_path.read_bytes())
    raw_manifest = local_source_manifest(ROOT, manifest['source_manifest'])
    hashes = {path: digest(path) for path in (manifest_path, corpus_path, raw_manifest)}
    documents = load_documents(corpus_path)
    catalogue = build_history_catalogue(documents, raw_manifest, manifest['corpus_version'])
    records = {row['document_id']: row for row in catalogue['records']}
    metadata_only = [doc for doc in documents if doc.document_type == 'law' and not doc.retrieval_eligible]
    if (len(metadata_only) != manifest['metadata_only_document_count']
            or len(documents) - len(metadata_only) != manifest['retrieval_eligible_document_count']
            or catalogue['corpus_sha256'] != manifest['corpus_sha256']):
        raise ValueError('law source review queue does not match active release')

    def original_pdf(doc):
        return [item['url'] for item in records[doc.document_id]['pdf_links']
                if item['role'] == 'original_publication']

    def bucket(doc):
        has_pdf = bool(original_pdf(doc))
        if doc.status in {'unknown', 'active'}:
            return 0 if has_pdf else 1
        return 2 if has_pdf else 3

    totals = Counter((doc.status, bool(original_pdf(doc))) for doc in metadata_only)
    with_pdf = sum(count for (_, linked), count in totals.items() if linked)
    priority = [doc for doc in metadata_only if bucket(doc) == 0]
    lines = [
        '# 法源正文及關聯覆核清單', '',
        f'語料版本：`{manifest["corpus_version"]}`。已比對 {len(documents)} 份本機官方快照的身分及雜湊。',
        (f'其中 {len(metadata_only)} 份未進入正文檢索：{with_pdf} 份有原刊 PDF 連結，'
         f'{len(metadata_only) - with_pdf} 份沒有標記為原刊的 PDF 連結。'),
        f'同時有原刊連結且本機效力欄為 `unknown` 或 `active`：{len(priority)} 份。', '',
        '效力欄和連結來自本機快照，製表未即時連線、未讀取原刊 PDF 或作法律效力判定。',
        '逐筆核對法規身分、原刊正文和時間適用；效力另找官方證據，不能從有無 PDF 推定。',
        '保留原始題庫和發布語料；任何採收錄或排除的決定需另留證據。', '',
        f'- 發布清單 SHA-256：`{hashes[manifest_path]}`',
        f'- 語料檔 SHA-256：`{hashes[corpus_path]}`',
        f'- 來源清單 SHA-256：`{hashes[raw_manifest]}`', '',
        '## 未有本機對應文件的關聯', '',
        '下列為官方快照所列關聯的標籤；標成「相關法規」不等於已核實修廢。', '',
        '| 本機文件 | 官方標籤 | 關聯對象 | 本機核對 |',
        '|---|---|---|---|',
    ]
    unresolved = [(row, link) for row in catalogue['records'] for link in row['relations']
                  if link['target_in_law_scope'] is True and not link['target_corpus_document_ids']]
    for row, link in unresolved:
        lines.append(f'| [{row["title"]}]({row["source_url"]})（`{row["document_id"]}`） | '
                     f'{link["official_relation_label"]} | [{link["target_title"]}]({link["target_url"]}) | '
                     f'未對應到編號 `{link["target_law_number"]}`；應先核對目標原件及收錄範圍。 |')
    if not unresolved:
        lines.append('| 無 | — | — | 沒有未對應且列入本地法律範圍的關聯。 |')
    for row in catalogue['records']:
        for link in row['relations']:
            if link.get('target_scope_basis') == 'portuguese_republic_assembly_statute':
                lines.append(f'| [{row["title"]}]({row["source_url"]}) | {link["official_relation_label"]} | '
                             f'[{link["target_title"]}]({link["target_url"]}) | '
                             '葡萄牙共和國議會制定的歷史文件，保留為關聯證據，不列作缺少本地法律正文。 |')
    lines.extend(['', '## 未進入正文檢索的來源', '',
                  '| 本機效力欄 | 有原刊連結 | 無原刊連結 |', '|---|---:|---:|'])
    for status in sorted({doc.status for doc in metadata_only}):
        lines.append(f'| `{status}` | {totals[(status, True)]} | {totals[(status, False)]} |')
    labels = [
        '優先：本機效力未知或標為有效，有原刊連結',
        '本機效力未知或標為有效，未找到原刊連結',
        '其他本機效力標籤，有原刊連結',
        '其他本機效力標籤，未找到原刊連結',
    ]
    for key, label in enumerate(labels):
        group = sorted((doc for doc in metadata_only if bucket(doc) == key), key=lambda doc: doc.document_id)
        if not group:
            continue
        lines.extend(['', f'### {label}（{len(group)} 筆）', '',
                      '| 文件 | 本機效力欄 | 原刊線索 |', '|---|---|---|'])
        for doc in group:
            pdfs = '、'.join(f'[原刊 {i}]({url})' for i, url in enumerate(original_pdf(doc), start=1))
            title = doc.title.replace('|', r'\|')
            lines.append(f'| [{title}]({doc.source_url})（`{doc.document_id}`） | `{doc.status}` | {pdfs or "未標記"} |')
    if any(digest(path) != before for path, before in hashes.items()):
        raise ValueError('law source inputs changed during audit')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    sys.stdout.write(render())
