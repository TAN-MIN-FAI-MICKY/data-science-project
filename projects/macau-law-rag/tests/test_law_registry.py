from macaugov_rag.law_registry import build_law_registry


def test_registry_supports_national_body_sources_and_stable_title_identity():
    national = [
        {"record_id": f"national-law-{i}", "scope": "national_law_in_macao",
         "title": f"《中華人民共和國{name}法》", "source_url": f"https://bo.dsaj.gov.mo/body{i}",
         "index_url": "https://bo.dsaj.gov.mo/bo/i/1999/leibasicacn/",
         "text_selection": {"heading": f"中華人民共和國{name}法", "kind": "articles"}}
        for i, name in enumerate(("國歌", "國籍"))
    ]
    first = build_law_registry(national, [])
    assert len(first) == 2
    assert all(item["scope"] == "national_law_in_macao" for item in first)
    assert first[0]["text_selection"] == national[0]["text_selection"]
    changed_ids = [dict(item, record_id=f"renumbered-{i}") for i, item in enumerate(reversed(national))]
    second = build_law_registry(changed_ids, first)
    assert [item["source_id"] for item in second] == [first[1]["source_id"], first[0]["source_id"]]


def test_new_inventory_ids_cannot_collide_with_retained_ids():
    inventory = [
        {"record_id": "macao-law-0001", "scope": "macao_local_law", "title": "第1/2025號法律",
         "source_url": "https://bo.dsaj.gov.mo/new"},
        {"record_id": "macao-law-0002", "scope": "macao_local_law", "title": "第1/2024號法律",
         "source_url": "https://bo.dsaj.gov.mo/old"},
    ]
    existing = [{"source_id": "macao-law-0001", "title": "第1/2024號法律", "document_type": "law",
                 "url": "https://bo.dsaj.gov.mo/old"}]
    result = build_law_registry(inventory, existing)
    assert result[1]["source_id"] == "macao-law-0001"
    assert result[0]["source_id"] != "macao-law-0001"
    assert build_law_registry(inventory, result) == result


def test_registry_sync_preserves_known_source_ids_and_adds_only_local_laws() -> None:
    inventory = [
        {
            "record_id": "macao-basic-law",
            "scope": "macao_local_law",
            "title": "《澳門基本法》",
            "source_url": "https://bo.dsaj.gov.mo/basic-law/",
        },
        {
            "record_id": "macao-law-0009",
            "scope": "macao_local_law",
            "title": "第9/2021號法律",
            "source_url": "https://www.bo.dsaj.gov.mo/cn/bo/a/link/9",
        },
        {
            "record_id": "national-law-1",
            "scope": "national_law_in_macao",
            "title": "《全國性法律》",
            "source_url": "https://bo.dsaj.gov.mo/basic-law/",
        },
    ]
    existing = [
        {
            "source_id": "consumer-rights-law-9-2021",
            "url": "https://bo.dsaj.gov.mo/bo/i/2021/28/lei09_cn.asp",
            "title": "第9/2021號法律《消費者權益保護法》",
            "language": "zh-hant",
            "department": "澳門特別行政區政府法務局",
            "document_type": "law",
            "effective_date": "2022-01-01",
            "status": "unknown",
        }
    ]

    result = build_law_registry(inventory, existing)

    assert [record["source_id"] for record in result] == [
        "macao-basic-law",
        "consumer-rights-law-9-2021",
    ]
    assert result[1]["url"] == existing[0]["url"]
    assert result[1]["effective_date"] == "2022-01-01"
    assert all(record["document_type"] == "law" for record in result)
    assert all(record["status"] == "unknown" for record in result)


def test_registry_sync_rejects_duplicate_local_law_numbers() -> None:
    inventory = [
        {
            "record_id": f"duplicate-{index}",
            "scope": "macao_local_law",
            "title": "第1/2024號法律",
            "source_url": f"https://bo.dsaj.gov.mo/law-{index}",
        }
        for index in range(2)
    ]

    try:
        build_law_registry(inventory, [])
    except ValueError as exc:
        assert "duplicate legal identifier" in str(exc)
    else:
        raise AssertionError("duplicate legal identifiers must not be published")
