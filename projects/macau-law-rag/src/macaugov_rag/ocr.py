from __future__ import annotations

from io import BytesIO


class TesseractPdfOcr:
    """Render one PDF page and OCR it with the optional Tesseract runtime."""

    def __init__(self, language: str = "chi_tra+chi_sim+eng", dpi: int = 220) -> None:
        self.language = language
        self.dpi = dpi

    def __call__(self, pdf_bytes: bytes, page_number: int) -> str:
        try:
            import pymupdf
            import pytesseract
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError("OCR requires the `ocr` extra and a local Tesseract binary") from exc
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            page = document[page_number - 1]
            pixmap = page.get_pixmap(dpi=self.dpi, alpha=False)
        image = Image.open(BytesIO(pixmap.tobytes("png")))
        return pytesseract.image_to_string(image, lang=self.language)
