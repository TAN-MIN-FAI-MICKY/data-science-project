"""Compare two corpus snapshots without inferring the applicability of a law."""
from __future__ import annotations

from collections.abc import Sequence

from .models import Document


def _identity(doc: Document) -> dict:
    return {'document_id': doc.document_id, 'title': doc.title, 'source_url': doc.source_url}


def build_law_update_report(
    previous: Sequence[Document], current: Sequence[Document], *, previous_version: str | None,
    version: str, snapshot_checked_at: str, history_catalogue: dict, article_versions: dict,
) -> dict:
    old = {doc.document_id: doc for doc in previous}
    new = {doc.document_id: doc for doc in current}
    coverage = {row['document_id']: row['version_chain_status'] for row in history_catalogue['records']}
    if coverage.keys() != new.keys() or history_catalogue['corpus_version'] != version:
        raise ValueError('歷史盤點與候選語料不相符。')
    if len(old) != len(previous) or len(new) != len(current):
        raise ValueError('更新比較發現重複來源識別。')

    def order(ids):
        return (_id for _id in sorted(ids))

    changed = []
    notices = []
    status_changes = []
    for key in order(new):
        doc = new[key]
        prior = old.get(key)
        if prior is not None and doc.text != prior.text:
            changed.append({**_identity(doc), 'previous_source_sha256': prior.content_hash,
                            'source_sha256': doc.content_hash})
        if prior is not None and (doc.status, doc.status_evidence) != (prior.status, prior.status_evidence):
            status_changes.append({**_identity(doc), 'previous_status': prior.status, 'status': doc.status,
                                   'status_evidence': doc.status_evidence})
        # 'expired' by itself does not establish repeal.
        if doc.status == 'expired' and doc.status_evidence and '廢止' in doc.status_evidence:
            notices.append({**_identity(doc), 'status_evidence': doc.status_evidence,
                            'new_notice': prior is None or (prior.status, prior.status_evidence)
                            != (doc.status, doc.status_evidence)})
    return {
        'schema_version': 1, 'previous_corpus_version': previous_version, 'corpus_version': version,
        'source_checked_at': snapshot_checked_at,
        'article_versions': {key: article_versions.get(key) for key in ('status', 'sha256', 'version_count')},
        'collected': [{**_identity(new[key]), 'retrieval_eligible': new[key].retrieval_eligible,
                       'status': new[key].status} for key in order(new)],
        'added': [_identity(new[key]) for key in order(new.keys() - old.keys())],
        'text_changed': changed,
        'missing_from_candidate': [_identity(old[key]) for key in order(old.keys() - new.keys())],
        'repealed': notices,
        'source_status_changed': status_changes,
        'unknown_status': [_identity(new[key]) for key in order(new) if new[key].status == 'unknown'],
        'history_gaps': [{**_identity(new[key]), 'version_chain_status': coverage[key]}
                         for key in order(new) if coverage[key] != 'verified'],
        'source_failures': [],
        'limits': '正文差異不等於確認修法；本輪未收錄不等於廢止。來源狀態及歷史盤點不代表完整法律效力覆核。',
    }
