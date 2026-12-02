from macaugov_rag.law_update_report import build_law_update_report
from macaugov_rag.models import Document


def test_report_distinguishes_raw_refresh_body_changes_removal_and_repeal():
    def law(key, **overrides):
        return Document(**({'document_id': key, 'title': key, 'department': '法務局', 'language': 'zh-hant',
                            'document_type': 'law', 'source_url': f'https://bo.dsaj.gov.mo/{key}',
                            'text': '舊正文', 'content_hash': 'a' * 64} | overrides))

    previous = [law(key) for key in ['html-only', 'changed', 'removed', 'with-notice', 'expired-only']]
    current = [law('html-only', content_hash='b' * 64), law('changed', text='新正文'), law('added'),
               law('with-notice', status='expired', status_evidence='本法規已被第1/2026號法律廢止'),
               law('expired-only', status='expired')]
    states = {row.document_id: 'unreviewed' for row in current} | {'added': 'verified'}
    report = build_law_update_report(
        previous, current, previous_version='old', version='new', snapshot_checked_at='2026-11-23T00:00:00+00:00',
        history_catalogue={'corpus_version': 'new', 'records': [
            {'document_id': key, 'version_chain_status': state} for key, state in states.items()]},
        article_versions={'status': 'ready', 'version_count': 1},
    )
    expected = {'added': ['added'], 'missing_from_candidate': ['removed'], 'text_changed': ['changed'],
                'repealed': ['with-notice'], 'unknown_status': ['added', 'changed', 'html-only'],
                'history_gaps': ['changed', 'expired-only', 'html-only', 'with-notice']}
    assert {key: [row['document_id'] for row in report[key]] for key in expected} == expected
    assert report['source_status_changed'][1]['status_evidence'] == '本法規已被第1/2026號法律廢止'
    assert report['repealed'][0]['new_notice'] is True
    assert report['source_failures'] == []
