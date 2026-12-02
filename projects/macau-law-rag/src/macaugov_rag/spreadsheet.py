from __future__ import annotations

import csv
from io import BytesIO, StringIO
from pathlib import PurePosixPath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


def _text_of(node: ElementTree.Element) -> str:
    return "".join(part.text or "" for part in node.iter() if part.tag.rsplit("}", 1)[-1] == "t")


def _column_number(cell_ref: str) -> int:
    letters = "".join(char for char in cell_ref if char.isalpha()).upper()
    value = 0
    for char in letters:
        value = value * 26 + ord(char) - ord("A") + 1
    return value


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xlsx_to_text(data: bytes, *, max_sheets: int = 100, max_rows_per_sheet: int = 100_000) -> str:
    """Extract readable row/cell values from a public XLSX without loading formulas."""
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile as exc:
        raise ValueError("spreadsheet is not a valid XLSX archive") from exc
    with archive:
        names = set(archive.namelist())
        workbook_path = "xl/workbook.xml"
        relationships_path = "xl/_rels/workbook.xml.rels"
        if workbook_path not in names:
            raise ValueError("XLSX workbook metadata is missing")

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            shared_root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared_strings = [_text_of(item) for item in shared_root if _local_name(item.tag) == "si"]

        workbook_root = ElementTree.fromstring(archive.read(workbook_path))
        relationships: dict[str, str] = {}
        if relationships_path in names:
            rel_root = ElementTree.fromstring(archive.read(relationships_path))
            relationships = {
                item.attrib.get("Id", ""): item.attrib.get("Target", "")
                for item in rel_root
                if _local_name(item.tag) == "Relationship"
            }

        sheets = [item for item in workbook_root.iter() if _local_name(item.tag) == "sheet"]
        if len(sheets) > max_sheets:
            raise ValueError("XLSX sheet count exceeds parser limit")
        parts: list[str] = []
        for sheet_index, sheet in enumerate(sheets, start=1):
            sheet_name = sheet.attrib.get("name", f"Sheet {sheet_index}")
            rel_id = next((value for key, value in sheet.attrib.items() if key.endswith("}id") or key == "id"), "")
            target = relationships.get(rel_id, f"worksheets/sheet{sheet_index}.xml")
            sheet_path = str(PurePosixPath("xl") / target.lstrip("/")) if not target.startswith("/") else target.lstrip("/")
            sheet_path = str(PurePosixPath(sheet_path))
            if sheet_path not in names:
                normalized_target = str(PurePosixPath("xl") / target.replace("../", ""))
                sheet_path = normalized_target
            if sheet_path not in names:
                continue
            root = ElementTree.fromstring(archive.read(sheet_path))
            sheet_lines = [f"## Sheet: {sheet_name}"]
            rows = [item for item in root.iter() if _local_name(item.tag) == "row"]
            if len(rows) > max_rows_per_sheet:
                raise ValueError(f"worksheet {sheet_name!r} exceeds parser row limit")
            for row in rows:
                values: list[str] = []
                for cell in row:
                    if _local_name(cell.tag) != "c":
                        continue
                    ref = cell.attrib.get("r", "")
                    cell_type = cell.attrib.get("t", "")
                    value_node = next((child for child in cell if _local_name(child.tag) == "v"), None)
                    if cell_type == "inlineStr":
                        value = _text_of(cell)
                    elif value_node is not None and value_node.text is not None:
                        value = value_node.text
                        if cell_type == "s":
                            try:
                                value = shared_strings[int(value)]
                            except (ValueError, IndexError):
                                pass
                    else:
                        value = _text_of(cell)
                    if value.strip():
                        values.append(f"{ref}={value.strip()}" if ref else value.strip())
                if values:
                    sheet_lines.append(" | ".join(values))
            if len(sheet_lines) > 1:
                parts.append("\n".join(sheet_lines))
        result = "\n\n".join(parts).strip()
        if not result:
            raise ValueError("XLSX contains no readable cell values")
        return result


def csv_to_text(data: bytes) -> str:
    """Convert a public CSV table to row-oriented text with stable separators."""
    decoded: list[tuple[int, str]] = []
    for encoding in ("utf-8-sig", "big5", "cp950", "gb18030", "latin-1"):
        try:
            text = data.decode(encoding, errors="replace")
        except LookupError:
            continue
        if encoding == "utf-8-sig" and "\ufffd" not in text:
            selected = text
            break
        replacements = text.count("\ufffd")
        cjk = sum("\u3400" <= char <= "\u9fff" for char in text)
        decoded.append((cjk * 2 - replacements * 10, text))
    else:
        selected = max(decoded, key=lambda item: item[0])[1] if decoded else ""
    if not selected:
        raise ValueError("CSV text could not be decoded")
    text = selected
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(StringIO(text), dialect))
    lines = [" | ".join(value.strip() for value in row) for row in rows if any(value.strip() for value in row)]
    if not lines:
        raise ValueError("CSV contains no readable rows")
    return "\n".join(lines)
