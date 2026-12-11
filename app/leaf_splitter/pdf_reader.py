"""PDF text extraction and line cleaning for the leakage-management source."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass(frozen=True)
class SourceLine:
    page: int
    text: str


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _clean_line(text: str) -> str:
    text = text.replace("\u00a0", " ").strip()
    return re.sub(r"\s+", " ", text)


def _normalize_text(text: str) -> str:
    text = _clean_line(text)
    text = re.sub(r"\s+([，。；：、）】》])", r"\1", text)
    text = re.sub(r"([（【《])\s+", r"\1", text)
    return text.strip()


def _join_lines(lines: list[SourceLine]) -> str:
    return _normalize_text("".join(line.text for line in lines))


def _is_page_marker(text: str) -> bool:
    return bool(re.fullmatch(r"[—-]\s*[0-9]+\s*[—-]", text))


def _is_structural_heading(text: str) -> bool:
    if re.fullmatch(r"第[一二三四五六七八九十百零]+章", text):
        return True
    if re.fullmatch(r"第[一二三四五六七八九十百零]+节.*", text):
        return True
    return text in {"总则", "机构与职责", "管理内容", "责任与监督", "附则", "附件"}


def extract_source_lines(pdf_path: Path) -> list[SourceLine]:
    """Extract text lines while dropping page numbers and chapter headings."""

    lines: list[SourceLine] = []
    document = pymupdf.open(pdf_path)
    try:
        for page_number, page in enumerate(document, start=1):
            for raw_line in page.get_text("text").splitlines():
                text = _clean_line(raw_line)
                if not text or _is_page_marker(text) or _is_structural_heading(text):
                    continue
                lines.append(SourceLine(page=page_number, text=text))
    finally:
        document.close()
    return lines
