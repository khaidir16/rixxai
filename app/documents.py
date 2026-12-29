"""Turn an uploaded file into text chunks."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

UPLOAD_EXTENSIONS: tuple[str, ...] = (".pdf", ".docx", ".txt", ".md")
MAX_PDF_PAGES = 400
# A .docx file is a zip archive, so cap what it may expand to. The XML parts
# hold the text and compress far better than pictures, so they get a tighter cap.
MAX_DOCX_UNPACKED_BYTES = 40 * 1024 * 1024
MAX_DOCX_XML_BYTES = 12 * 1024 * 1024
CHUNK_CHARS = 900
CHUNK_OVERLAP_CHARS = 150
EXTRACT_TIMEOUT_SECONDS = 30.0
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_UNREADABLE = "Berkas terlalu rumit atau terlalu lama dibaca. Coba berkas yang lebih sederhana."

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


def extract_text_isolated(filename: str, payload: bytes) -> tuple[str, bool]:
    """Read a file in a child process and return its text and whether the text was cut.

    A hostile file can make a parser spin or allocate without end. The child
    runs under CPU and memory limits, is killed after a timeout, and starts
    with an environment that holds no secrets.
    """
    extension = extension_of(filename)
    if extension not in UPLOAD_EXTENSIONS:
        allowed = ", ".join(UPLOAD_EXTENSIONS)
        raise DocumentError(f"Jenis berkas tidak didukung. Unggah berkas {allowed}.")
    # The child sees the same import path as this process, and nothing else from its environment.
    import_path = os.pathsep.join([str(_PROJECT_ROOT), *(entry for entry in sys.path if entry)])
    environment = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": import_path}
    try:
        # The command is fixed, and `extension` is one of UPLOAD_EXTENSIONS.
        finished = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "app.extract_worker", extension],
            input=payload,
            stdout=subprocess.PIPE,
            # Parser warnings can run to megabytes, and nothing reads them.
            stderr=subprocess.DEVNULL,
            timeout=EXTRACT_TIMEOUT_SECONDS,
            env=environment,
            cwd=_PROJECT_ROOT,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise DocumentError(_UNREADABLE) from error
    try:
        result = json.loads(finished.stdout)
    except ValueError as error:
        # The child was stopped by a resource limit before it could answer.
        raise DocumentError(_UNREADABLE) from error
    if not isinstance(result, dict) or not result.get("ok"):
        message = result.get("error") if isinstance(result, dict) else None
        raise DocumentError(str(message or _UNREADABLE))
    return str(result.get("text", "")), bool(result.get("cut"))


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


def _is_markup(member: str) -> bool:
    return member.lower().endswith((".xml", ".rels"))


def _extract_docx(payload: bytes) -> str:
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
        unpacked = sum(entry.file_size for entry in entries)
        markup = sum(entry.file_size for entry in entries if _is_markup(entry.filename))
        if unpacked > MAX_DOCX_UNPACKED_BYTES or markup > MAX_DOCX_XML_BYTES:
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
