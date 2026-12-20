"""Read a resume (PDF, Word or text), split it into chunks, and scrub contact details."""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

_CONTACT = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),                          # email
    re.compile(r"\+?\d[\d\s().-]{7,}\d"),                             # phone
    re.compile(r"\b(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)+(?:/[\w./%-]*)?\b(?=\s|$|\|)"),  # urls
]
SUPPORTED = (".pdf", ".docx", ".txt", ".md")


@lru_cache(maxsize=16)
def _read(path: str, mtime: float) -> str:
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join((p.extract_text() or "") for p in PdfReader(path).pages)
    if suffix == ".docx":
        import docx

        d = docx.Document(path)
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return Path(path).read_text(errors="ignore")


def resume_text(path: str | Path) -> str:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Resume not found: {p}. Upload it again on the My profile tab.")
    if p.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported resume type {p.suffix}. Use PDF, Word (.docx) or text.")
    return _read(str(p), p.stat().st_mtime)


def scrub_contact(text: str) -> str:
    """Remove email, phone and links, and drop the name/contact header lines."""
    lines = text.splitlines()
    # The first two lines of a resume are almost always the name and the contact line.
    body = "\n".join(lines[2:]) if len(lines) > 4 else text
    for pat in _CONTACT:
        body = pat.sub("[removed]", body)
    return body


def resume_chunks(text: str, words: int = 45) -> list[str]:
    """Bullet-sized pieces of the resume (embedding models only read ~256 tokens at a time)."""
    body = scrub_contact(text)
    parts = re.split(r"\n\s*[•●▪\-–*]\s*|\n(?=[A-Z][A-Za-z ]+\n)", body)
    chunks, buf = [], []
    for part in parts:
        part = re.sub(r"\s+", " ", part).strip()
        if not part:
            continue
        buf.append(part)
        if sum(len(b.split()) for b in buf) >= words:
            chunks.append(" ".join(buf))
            buf = []
    if buf:
        chunks.append(" ".join(buf))
    return [c for c in chunks if len(c.split()) >= 4] or [re.sub(r"\s+", " ", body)[:2000]]


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]
