"""Recover an interrupted multi-file updater publication before local reads."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

CORPUS = Path('data/processed/corpus.jsonl')
MANIFEST = Path('data/processed/manifest.json')
REGISTRY = Path('data/sources/law_rag_registry.json')
HISTORY = Path('data/processed/law_history_catalogue.json')
SIDECARS = (
    Path('data/sources/law_inventory.json'), REGISTRY,
    Path('data/sources/law_coverage_audit.json'), HISTORY,
    Path('docs/LAW_SOURCE_INVENTORY.md'), Path('docs/LAW_COVERAGE_GAPS.md'), Path('docs/LAW_HISTORY_GAPS.md'),
)
RELEASE_FILES = (*SIDECARS, CORPUS, MANIFEST)
_STATE = Path('data/processed/.law-release')


def file_sha(path: Path) -> str | None:
    if not path.is_file():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def local_file(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or relative.anchor or '..' in relative.parts:
        raise ValueError('更新原件須使用專案內的相對路徑。')
    path = root / relative
    if path.resolve() != path:
        raise ValueError('更新原件不能透過捷徑跳轉。')
    return path


def publication_backups(root: Path, stamp: str) -> tuple[Path, Path]:
    if not isinstance(stamp, str) or not re.fullmatch(r'[0-9]{8}T[0-9]{12}Z', stamp):
        raise ValueError('更新備份時間標記無法辨識。')
    return (local_file(root, CORPUS.with_name(f'{CORPUS.name}.{stamp}.bak')),
            local_file(root, MANIFEST.with_name(f'{MANIFEST.name}.{stamp}.bak')))


def _recover(root: Path, state: Path) -> None:
    pending = state / 'pending.json'
    if not pending.exists():
        return
    journal = json.loads(pending.read_bytes())
    before = journal.get('before') if isinstance(journal, dict) else None
    if not isinstance(before, dict) or set(before) != {path.as_posix() for path in RELEASE_FILES}:
        raise ValueError('更新回復紀錄不完整，無法安全讀取資料。')
    abandoned_backups = publication_backups(root, journal.get('backup_stamp'))
    for index, relative in enumerate(RELEASE_FILES):
        expected = before[relative.as_posix()]
        if expected is not None and file_sha(state / f'{index}.bak') != expected:
            raise ValueError('更新回復備份不符，無法安全讀取資料。')
    staged = state / 'restore.next'
    for index, relative in enumerate(RELEASE_FILES):
        target = local_file(root, relative)
        expected = before[relative.as_posix()]
        if file_sha(target) == expected:
            continue
        if expected is None:
            target.unlink(missing_ok=True)
        else:
            shutil.copy2(state / f'{index}.bak', staged)
            os.replace(staged, target)
    # A later manual rollback must only see backups from completed publications.
    for backup in abandoned_backups:
        backup.unlink(missing_ok=True)
    pending.unlink()
    _discard_backups(state)


def _discard_backups(state: Path) -> None:
    for index in range(len(RELEASE_FILES)):
        try:
            (state / f'{index}.bak').unlink(missing_ok=True)
        except OSError:
            pass  # A committed release no longer depends on these files.


@contextmanager
def release_access(root: Path):
    """Serialize the filesystem part of publication and local runtime loading."""
    state = local_file(root, _STATE)
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt

            # Windows permits locking one byte beyond EOF. The OS drops it on process exit.
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        _recover(root, state)
        yield


@contextmanager
def release_transaction(root: Path, before: dict[Path, str | None], *, backup_stamp: str):
    """Write the undo record before touching active files; caller holds release_access."""
    state = local_file(root, _STATE)
    if any(path.exists() for path in publication_backups(root, backup_stamp)):
        raise FileExistsError('更新備份名稱已存在，請重新執行更新。')
    for index, relative in enumerate(RELEASE_FILES):
        if before[relative] is not None:
            backup = state / f'{index}.bak'
            shutil.copy2(local_file(root, relative), backup)
            if file_sha(backup) != before[relative]:
                raise ValueError('更新期間正式資料已變更，請重新執行更新。')
    staged = state / 'pending.next'
    journal = {'before': {path.as_posix(): before[path] for path in RELEASE_FILES}, 'backup_stamp': backup_stamp}
    staged.write_text(json.dumps(journal), encoding='utf-8')
    pending = state / 'pending.json'
    os.replace(staged, pending)
    try:
        yield
        # Removing the undo record is the commit point. A killed process leaves it for the next reader.
        pending.unlink()
    except BaseException:
        _recover(root, state)
        raise
    _discard_backups(state)
