from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "src"))

from macaugov_rag.law_registry import build_law_registry


def main() -> None:
    inventory_path = PROJECT_ROOT / "data" / "sources" / "law_inventory.json"
    registry_path = PROJECT_ROOT / "data" / "sources" / "law_rag_registry.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    existing = json.loads(registry_path.read_text(encoding="utf-8"))
    registry = build_law_registry(inventory["records"], existing)
    staged = registry_path.with_suffix(".json.next")
    staged.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.replace(staged, registry_path)
    finally:
        staged.unlink(missing_ok=True)
    print(json.dumps({
        "local_law_sources": sum(item.get("scope") == "macao_local_law" for item in registry),
        "national_law_sources": sum(item.get("scope") == "national_law_in_macao" for item in registry),
        "excluded_without_body_source": len(inventory["records"]) - len(registry),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
