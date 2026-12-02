"""Prepare the complete Windows updater release before replacing the active corpus."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from macaugov_rag.law_release import (
    CORPUS,
    HISTORY,
    MANIFEST,
    REGISTRY,
    RELEASE_FILES,
    SIDECARS,
    file_sha,
    local_file,
    publication_backups,
    release_access,
    release_transaction,
)
from macaugov_rag.law_update_report import build_law_update_report
from macaugov_rag.manifest import build_manifest
from macaugov_rag.store import load_documents, publish_corpus_atomic

RECIPE = Path('data/sources/article_version_rules.json')
FAILURE = Path('data/processed/law_update_failure.json')


def prepare_workspace(root: Path, candidate: Path) -> None:
    shutil.copytree(root / 'scripts', candidate / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    (candidate / 'docs').mkdir()
    # Reserve existing names so a replay/retry at the same timestamp keeps the former raw snapshot.
    for snapshot in (root / 'data/raw').glob('law-rag-refresh-*'):
        (candidate / 'data/raw' / snapshot.name).mkdir(parents=True)
    files = [CORPUS, MANIFEST, REGISTRY]
    if (root / CORPUS).is_file():
        files += [Path(doc.scan_review.source_path) for doc in load_documents(root / CORPUS, project_root=root)
                  if doc.scan_review]
    if (root / RECIPE).is_file():
        recipe = json.loads((root / RECIPE).read_bytes())
        files += [RECIPE, *(Path(row['path']) for row in recipe['sources'].values())]
    for relative in dict.fromkeys(files):
        source = local_file(root, relative)
        if relative in (CORPUS, MANIFEST) and not source.is_file():
            continue
        target = candidate / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def run_step(root: Path, title: str, script: Path, *args: str) -> None:
    print(title, flush=True)
    subprocess.run([sys.executable, str(script), *args], cwd=root, check=True)


def write_json(path: Path, payload: dict) -> str:
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.next', delete=False) as temporary:
        staged = Path(temporary.name)
        temporary.write(raw)
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()


def publish(root: Path, candidate: Path, before: dict[Path, str | None]) -> dict:
    if any(file_sha(root / relative) != expected for relative, expected in before.items()):
        raise ValueError('準備更新期間正式資料已變更，請重新執行更新。')
    manifest = json.loads((candidate / MANIFEST).read_bytes())
    documents = load_documents(candidate / CORPUS, project_root=candidate)
    previous = load_documents(root / CORPUS, project_root=root) if before[CORPUS] else []
    approved_scans = {doc.document_id: doc.scan_review for doc in previous if doc.scan_review}
    if {doc.document_id: doc.scan_review for doc in documents if doc.scan_review} != approved_scans:
        raise ValueError('日常更新不能改動或移除已覆核的原刊。')
    canonical = build_manifest(documents)
    if any(canonical[field] != manifest[field] for field in ('corpus_version', 'corpus_sha256', 'document_count')):
        raise ValueError('候選語料與 manifest 不符。')
    for relative in SIDECARS:
        if not (candidate / relative).is_file():
            raise FileNotFoundError(f'更新缺少候選報告或清單：{relative}')
    binding = manifest.get('article_versions', {})
    if binding.get('status') == 'ready':
        relative = Path(binding['path'])
        artifact = local_file(candidate, relative)
        destination = local_file(root, relative)
        if file_sha(artifact) != binding['sha256']:
            raise ValueError('候選條文版本檔雜湊不符。')
        if destination.is_file():
            if file_sha(destination) != binding['sha256']:
                raise ValueError('既有條文版本檔雜湊不符。')
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(artifact, destination)
    snapshot_path = Path(manifest['raw_snapshot_dir'])
    raw_root = candidate / 'data/raw'
    if snapshot_path.parent != raw_root or snapshot_path.resolve() != snapshot_path:
        raise ValueError('候選快照不在預期的原件目錄。')
    raw_target = local_file(root, Path('data/raw') / snapshot_path.name)
    previous_manifest = json.loads((root / MANIFEST).read_bytes()) if before[MANIFEST] else {}
    snapshot = json.loads((snapshot_path / 'source_manifest.json').read_bytes())
    report = build_law_update_report(
        previous, documents, previous_version=previous_manifest.get('corpus_version'),
        version=manifest['corpus_version'], snapshot_checked_at=snapshot['captured_at'],
        history_catalogue=json.loads((candidate / HISTORY).read_bytes()), article_versions=binding,
    )
    report_hash = write_json(candidate / 'update-report.json', report)
    report_path = Path(f'data/processed/update_reports/{report_hash}.json')
    report_target = local_file(root, report_path)
    report_target.parent.mkdir(parents=True, exist_ok=True)
    if report_target.exists():
        if file_sha(report_target) != report_hash:
            raise ValueError('既有更新報告雜湊不符。')
    else:
        os.replace(candidate / 'update-report.json', report_target)
    raw_target.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.rename(raw_target)

    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')
    corpus_backup, manifest_backup = publication_backups(root, stamp)
    metadata = {key: value for key, value in manifest.items() if key not in canonical}
    metadata.update(raw_snapshot_dir=str(raw_target), source_manifest=str(raw_target / 'source_manifest.json'),
                    corpus_backup=str(corpus_backup), manifest_backup=str(manifest_backup),
                    update_report={'path': report_path.as_posix(), 'sha256': report_hash})
    with release_transaction(root, before, backup_stamp=stamp):
        for relative in SIDECARS:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(candidate / relative, target)
        return publish_corpus_atomic(root / CORPUS, documents, manifest_path=root / MANIFEST,
                                     backup_path=corpus_backup, manifest_backup_path=manifest_backup,
                                     manifest_metadata=metadata, project_root=root)


def main() -> None:
    before = {}
    with tempfile.TemporaryDirectory(prefix='.law-update-', dir=ROOT) as temporary:
        candidate = Path(temporary)
        failure_file = candidate / 'source-failure.json'
        step = 'workspace'
        try:
            with release_access(ROOT):
                before = {path: file_sha(ROOT / path) for path in RELEASE_FILES}
                prepare_workspace(ROOT, candidate)
            for step, script, title in (
                ('inventory', 'build_law_inventory.py', '同步澳門法務局法律索引…'),
                ('registry', 'sync_law_registry.py', '更新候選法律來源清單…'),
                ('refresh', 'refresh_law_corpus.py', '下載並驗證候選語料…'),
                ('coverage', 'audit_law_coverage.py', '重建候選法源覆蓋清單…'),
                ('history', 'build_law_history.py', '重建候選修廢與歷史證據盤點…'),
            ):
                extra = ('--failure-file', str(failure_file)) if step == 'refresh' else ()
                run_step(candidate, title, candidate / 'scripts' / script, *extra)
            if (ROOT / 'data/models/ready.json').is_file():
                step = 'semantic_index'
                run_step(ROOT, '建立候選語意索引…', ROOT / 'scripts/prepare_semantic.py',
                         '--corpus', str(candidate / CORPUS))
            step = 'publish'
            print('候選資料驗證完成，正在發布…', flush=True)
            with release_access(ROOT):
                manifest = publish(ROOT, candidate, before)
        except (Exception, KeyboardInterrupt) as error:
            failure = json.loads(failure_file.read_bytes()) if failure_file.is_file() else None
            write_json(ROOT / FAILURE, {'schema_version': 1, 'failed_at': datetime.now(UTC).isoformat(),
                                        'failed_step': step, 'error_type': type(error).__name__,
                                        'source_failure': failure, 'previous_release_unchanged': bool(before) and all(
                                            file_sha(ROOT / path) == checked for path, checked in before.items())})
            print(f'更新失敗紀錄：{FAILURE.as_posix()}', flush=True)
            raise
    print(f"已發布語料版本：{manifest['corpus_version']}", flush=True)
    print(f"新版差異報告：{manifest['update_report']['path']}", flush=True)


if __name__ == '__main__':
    main()
