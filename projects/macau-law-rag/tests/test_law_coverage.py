from macaugov_rag.law_coverage import audit_law_coverage


def test_audit_distinguishes_exact_sources_amendments_and_missing_laws() -> None:
    inventory = [
        {
            "record_id": "basic-law",
            "scope": "macao_local_law",
            "title": "《澳門基本法》",
            "source_url": "https://bo.dsaj.gov.mo/basic-law/",
        },
        {
            "record_id": "consumer-law",
            "scope": "macao_local_law",
            "title": "第9/2021號法律《消費者權益保護法》",
            "source_url": "https://bo.dsaj.gov.mo/lei09",
        },
        {
            "record_id": "labor-law",
            "scope": "macao_local_law",
            "title": "第7/2008號法律《勞動關係法》",
            "source_url": "https://bo.dsaj.gov.mo/lei07",
        },
        {
            "record_id": "missing-law",
            "scope": "macao_local_law",
            "title": "第1/2020號法律《測試法律》",
            "source_url": "https://bo.dsaj.gov.mo/lei01",
        },
        {
            "record_id": "national-law",
            "scope": "national_law_in_macao",
            "title": "《測試全國性法律》",
            "source_url": "https://bo.dsaj.gov.mo/basic-law/",
        },
    ]
    corpus = [
        {
            "document_id": "basic-law-source",
            "title": "《澳門基本法》",
            "source_url": "https://www.bo.dsaj.gov.mo/basic-law/",
            "document_type": "law",
        },
        {
            "document_id": "consumer-amendment",
            "title": "第9/2021號法律《消費者權益保護法》",
            "source_url": "https://bo.dsaj.gov.mo/lei09",
            "document_type": "law",
        },
        {
            "document_id": "labor-amendment",
            "title": "第23/2024號法律《修改第7/2008號法律〈勞動關係法〉》",
            "source_url": "https://bo.dsaj.gov.mo/lei23",
            "document_type": "law",
        },
    ]

    result = audit_law_coverage(inventory, corpus)

    assert result["records"]["basic-law"]["coverage_status"] == "source_snapshot_present"
    assert result["records"]["consumer-law"]["coverage_status"] == "source_snapshot_present"
    assert result["records"]["labor-law"]["coverage_status"] == "amendments_only"
    assert result["records"]["labor-law"]["matched_corpus_document_ids"] == ["labor-amendment"]
    assert result["records"]["missing-law"]["coverage_status"] == "not_found"
    assert result["records"]["national-law"]["coverage_status"] == "not_found"
    assert result["counts"] == {
        "source_snapshot_present": 2,
        "amendments_only": 1,
        "not_found": 2,
    }
