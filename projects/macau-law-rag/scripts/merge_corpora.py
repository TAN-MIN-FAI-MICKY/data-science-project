from __future__ import annotations

import argparse
import json
from pathlib import Path

from macaugov_rag.store import load_documents, merge_document_versions


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge document JSONL corpora and preserve superseded versions")
    parser.add_argument("--inputs", nargs="+", required=True, help="source JSONL corpora")
    parser.add_argument("--output", default="data/processed/corpus.jsonl")
    parser.add_argument("--history", default="data/processed/document_versions.jsonl")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = root / args.output
    incoming = []
    for input_path in args.inputs:
        path = Path(input_path)
        incoming.extend(load_documents(path if path.is_absolute() else root / path))
    previous = load_documents(output) if output.exists() else []
    merged = merge_document_versions(incoming, previous, root / args.history)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(document.model_dump(mode="json"), ensure_ascii=False) for document in merged) + "\n",
        encoding="utf-8",
    )
    print(f"merged {len(merged)} current documents into {output}")


if __name__ == "__main__":
    main()
