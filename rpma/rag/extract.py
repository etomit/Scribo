"""Extraction de texte des documents de référence (PDF, DOCX, MD, TXT, CSV) et découpage."""

from __future__ import annotations

import re
from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".md", ".markdown", ".txt", ".csv"}


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join((p.extract_text() or "") for p in reader.pages)
    if ext == ".docx":
        import docx  # python-docx

        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="replace")


def chunk_text(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    """Découpe par paragraphes, en morceaux d'environ `size` caractères avec recouvrement."""
    text = re.sub(r"\r\n?", "\n", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=#)", text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        while len(p) > size * 1.5:  # paragraphe géant : coupe aux phrases
            cut = p.rfind(". ", 0, size)
            cut = cut + 1 if cut > size // 3 else size
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(p[:cut].strip())
            p = p[max(0, cut - overlap):].strip()
        if len(cur) + len(p) + 1 <= size:
            cur = f"{cur}\n{p}" if cur else p
        else:
            if cur:
                chunks.append(cur)
            tail = cur[-overlap:] if cur and overlap else ""
            cur = (tail + "\n" + p).strip() if tail else p
    if cur:
        chunks.append(cur)
    return [c for c in chunks if len(c) > 20]
