from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

from macaugov_rag.pdf import document_from_pdf
from macaugov_rag.store import load_documents


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and ingest an official PDF with page-level provenance")
    parser.add_argument("--pdf-url", required=True)
    parser.add_argument("--source-url", help="official page that links to the PDF; defaults to the PDF URL")
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--department", required=True)
    parser.add_argument("--language", choices=["zh-hant", "zh-hans", "en"], required=True)
    parser.add_argument("--document-type", default="law")
    parser.add_argument("--last-updated")
    parser.add_argument("--ocr", action="store_true", help="detect pages that need OCR review and stop before ingestion")
    parser.add_argument("--output", default="data/processed/documents.jsonl")
    parser.add_argument("--raw-dir", default="data/raw/pdf")
    args = parser.parse_args()

    request = Request(args.pdf_url, headers={"User-Agent": "MacauGov-RAG/0.1 (public information research)"})
    with urlopen(request, timeout=45) as response:
        pdf_bytes = response.read()
    raw_root = Path(args.raw_dir)
    raw_root.mkdir(parents=True, exist_ok=True)
    (raw_root / f"{args.document_id}.pdf").write_bytes(pdf_bytes)
    spec = {
        "document_id": args.document_id,
        "title": args.title,
        "department": args.department,
        "language": args.language,
        "document_type": args.document_type,
        "source_url": args.source_url or args.pdf_url,
        "file_url": args.pdf_url,
        "last_updated": args.last_updated,
    }
    ocr_fallback = None
    if args.ocr:
        from macaugov_rag.ocr import TesseractPdfOcr

        ocr_fallback = TesseractPdfOcr()
    document = document_from_pdf(spec, pdf_bytes, ocr_fallback=ocr_fallback)
    output = Path(args.output)
    records = load_documents(output) if output.exists() else []
    records = [item for item in records if item.document_id != document.document_id]
    records.append(document)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(item.model_dump(mode="json"), ensure_ascii=False) for item in records) + "\n",
        encoding="utf-8",
    )
    print(f"ingested {document.document_id} with {len(document.pages)} text pages into {output}")


if __name__ == "__main__":
    main()
