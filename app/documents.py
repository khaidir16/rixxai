"""Turn an uploaded file into text chunks."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass

UPLOAD_EXTENSIONS: tuple[str, ...] = (".pdf", ".docx", ".txt", ".md")
MAX_PDF_PAGES = 400
# A .docx file is a zip archive, so cap what it may expand to.
MAX_DOCX_UNPACKED_BYTES = 60 * 1024 * 1024
CHUNK_CHARS = 900
CHUNK_OVERLAP_CHARS = 150

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n{2,}")
_INLINE_SPACE = re.compile(r"[ \t\f\v]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")


class DocumentError(ValueError):
    """Raised with a message that is safe to show to the person who uploaded."""


@dataclass(frozen=True)
class Chunked:
    chunks: tuple[str, ...]
    chars: int
    truncated: bool


def extension_of(filename: str) -> str:
    _, dot, suffix = filename.rpartition(".")
    return f".{suffix.lower()}" if dot else ""


def extract_text(filename: str, payload: bytes) -> str:
    extension = extension_of(filename)
    if extension == ".pdf":
        text = _extract_pdf(payload)
    elif extension == ".docx":
        text = _extract_docx(payload)
    elif extension in (".txt", ".md"):
        text = payload.decode("utf-8-sig", errors="replace")
    else:
        allowed = ", ".join(UPLOAD_EXTENSIONS)
        raise DocumentError(f"Jenis berkas tidak didukung. Unggah berkas {allowed}.")
    text = _normalize(text)
    if not text:
        raise DocumentError(
            "Berkas tidak berisi teks yang bisa dibaca. PDF hasil pindai perlu OCR lebih dulu."
        )
    return text


def chunk_text(text: str, max_chunks: int) -> Chunked:
    chunks: list[str] = []
    current = ""
    for sentence in _sentences(text):
        if current and len(current) + 1 + len(sentence) > CHUNK_CHARS:
            chunks.append(current)
            current = _overlap_tail(current)
        current = f"{current} {sentence}".strip() if current else sentence
    if current:
        chunks.append(current)
    truncated = len(chunks) > max_chunks
    return Chunked(tuple(chunks[:max_chunks]), len(text), truncated)


def _sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for part in _SENTENCE_BREAK.split(text):
        part = part.strip()
        while len(part) > CHUNK_CHARS:
            sentences.append(part[:CHUNK_CHARS])
            part = part[CHUNK_CHARS:]
        if part:
            sentences.append(part)
    return sentences


def _overlap_tail(chunk: str) -> str:
    tail = chunk[-CHUNK_OVERLAP_CHARS:]
    _, space, rest = tail.partition(" ")
    return rest if space else ""


def _normalize(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_INLINE_SPACE.sub(" ", line).strip() for line in text.split("\n")]
    return _MANY_NEWLINES.sub("\n\n", "\n".join(lines)).strip()


def _extract_pdf(payload: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(payload))
        if reader.is_encrypted:
            raise DocumentError("PDF terkunci kata sandi. Buka kuncinya lalu unggah lagi.")
        pages = reader.pages[:MAX_PDF_PAGES]
        return "\n\n".join(page.extract_text() or "" for page in pages)
    except DocumentError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as error:
        raise DocumentError("PDF rusak atau tidak bisa dibaca.") from error


def _extract_docx(payload: bytes) -> str:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            unpacked = sum(entry.file_size for entry in archive.infolist())
        if unpacked > MAX_DOCX_UNPACKED_BYTES:
            raise DocumentError("Berkas Word terlalu besar setelah dibuka.")
        document = Document(io.BytesIO(payload))
    except DocumentError:
        raise
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError) as error:
        raise DocumentError("Berkas Word rusak atau tidak bisa dibaca.") from error
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)
