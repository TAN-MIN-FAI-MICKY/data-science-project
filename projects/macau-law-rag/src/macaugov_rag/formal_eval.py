"""Shared acceptance gate for the frozen Macau law benchmark."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import replace
from pathlib import Path

from .article_versions import load_article_versions
from .law_release import local_file
from .release_eval import GoldCase, load_gold, sha256_file
from .text import normalize_text

FROZEN_GOLD_PATH = Path('data/eval/gold.v2.candidate-60.jsonl')

_FROZEN_EXPECTATION_FIELDS = (
    'answerable', 'expected_documents', 'expected_article_for_review', 'requested_date',
    'candidate_source_url', 'candidate_source_sha256', 'candidate_source_pages', 'acceptance_card',
)


def _jsonl_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def same_frozen_expectations(candidate: dict, draft: dict) -> bool:
    fields = _FROZEN_EXPECTATION_FIELDS
    if draft.get('answerable') is False:
        fields += ('expected_abstain_reason',)
    return all(json.dumps(candidate.get(field), sort_keys=True) == json.dumps(draft.get(field), sort_keys=True)
               for field in fields)


def pilot_overlaps_frozen(cases: list[GoldCase], frozen: Path, version: str) -> bool:
    """Protect the holdout from the development CLI, even when rows were copied."""
    if not frozen.exists():
        return False  # A standalone development snapshot may not have a formal set yet.

    def question_key(text: str) -> str:
        return normalize_text(unicodedata.normalize('NFKC', text)).replace(' ', '')

    baseline = load_gold(frozen, version, mode='pilot')
    ids = {case.case_id.strip().casefold() for case in baseline}
    questions = {question_key(case.question) for case in baseline}
    return any(case.case_id.strip().casefold() in ids or question_key(case.question) in questions for case in cases)


def approved_cases(gold: Path, frozen: Path, leakage: Path, version: str, corpus_digest: str) -> list[GoldCase]:
    try:
        cases = load_gold(gold, version, mode='release')
    except ValueError as error:
        # Keep validator output, question text, and reviewer information out of the report.
        reason = 'draft_or_unapproved_cases' if 'review_status=' in str(error) else 'invalid_approval_or_corpus_binding'
        raise ValueError(reason) from None
    baseline = load_gold(frozen, version, mode='pilot')
    def identities(rows):
        return [(row.case_id, row.question, row.language) for row in rows]

    if (len(cases) != 60 or len({row.case_id for row in cases}) != 60
            or identities(cases) != identities(baseline) or any(row.language != 'zh-hant' for row in cases)):
        raise ValueError('case_list_does_not_match_frozen_60')
    bound = []
    for case, signed, draft in zip(cases, _jsonl_rows(gold), _jsonl_rows(frozen), strict=True):
        if not same_frozen_expectations(signed, draft):
            raise ValueError('expected_evidence_differs_from_frozen_case')
        if case.answerable:
            url = draft.get('candidate_source_url')
            digest = draft.get('candidate_source_sha256')
            pages = draft.get('candidate_source_pages')
            if (not isinstance(url, str) or not url.startswith('https://') or not isinstance(digest, str)
                    or not re.fullmatch(r'[a-f0-9]{64}', digest) or not isinstance(pages, list)
                    or any(type(page) is not int or page < 1 for page in pages)):
                raise ValueError('approved_source_binding_missing')
            if signed.get('source_url_checked') != url:
                raise ValueError('checked_source_differs_from_frozen_case')
            case = replace(case, expected_source=(url, digest, tuple(pages)))
        bound.append(case)
    report = json.loads(leakage.read_bytes())
    required = {'gold_file_sha256': sha256_file(gold), 'corpus_file_sha256': corpus_digest,
                'strict': True, 'cases': 60, 'accepted': 60, 'rejected': 0, 'leakage_count': 0, 'rejected_cases': []}
    if (not isinstance(report, dict) or report.get('strict') is not True
            or any(report.get(key) != value for key, value in required.items())):
        raise ValueError('strict_leakage_report_mismatch')
    return bound


def check_article_version_bundle(root: Path, manifest: dict) -> tuple[Path, dict[Path, str]]:
    """Validate the runtime's version bundle and pin the precise original files it names."""
    try:
        root = root.resolve()
        binding = manifest['article_versions']
        artifact = local_file(root, Path(binding['path']))
        payload = artifact.read_bytes()
        if binding.get('status') != 'ready' or hashlib.sha256(payload).hexdigest() != binding['sha256']:
            raise ValueError('unusable bundle')
        load_article_versions(artifact, root, manifest['corpus_version'], expected_sha256=binding['sha256'])
        files = {artifact: binding['sha256']}
        for source in json.loads(payload)['sources']:
            original = local_file(root, Path(source['path']))
            if files.setdefault(original, source['sha256']) != source['sha256']:
                raise ValueError('inconsistent fingerprints for the same version evidence path')
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        raise ValueError('article_version_bundle_mismatch') from None
    return artifact, files


def version_files_match(files: dict[Path, str]) -> bool:
    """Keep the original files and bundle bound through dispatch and reporting."""
    try:
        return all(path.resolve() == path and sha256_file(path) == digest for path, digest in files.items())
    except OSError:
        return False
