from __future__ import annotations

import asyncio
import io

import pytest
from starlette.requests import Request

from app.config import ConfigError, RateRule, Settings
from app.documents import CHUNK_CHARS, DocumentError, chunk_text, extract_text
from app.gate import ConcurrencyGate, QueueFullError
from app.ratelimit import RateLimiter, client_address
from app.reasoning import ReasoningSplitter


def joined(pieces: list[tuple[str, str]], kind: str) -> str:
    return "".join(text for piece_kind, text in pieces if piece_kind == kind)


class TestConcurrencyGate:
    def test_grants_slots_up_to_limit_then_queues_in_arrival_order(self) -> None:
        gate = ConcurrencyGate(limit=2, max_waiting=5)
        first, second, third, fourth = (gate.enter() for _ in range(4))

        assert (first.granted, second.granted, third.granted, fourth.granted) == (True, True, False, False)
        assert (gate.position(third), gate.position(fourth)) == (1, 2)

        gate.leave(first)

        assert third.granted and not fourth.granted
        assert gate.position(fourth) == 1
        assert gate.active == 2

    def test_waiting_ticket_that_leaves_does_not_consume_a_slot(self) -> None:
        gate = ConcurrencyGate(limit=1, max_waiting=5)
        active, abandoned, patient = gate.enter(), gate.enter(), gate.enter()

        gate.leave(abandoned)
        gate.leave(active)

        assert patient.granted
        assert (gate.active, gate.waiting) == (1, 0)

    def test_rejects_ticket_when_queue_is_full(self) -> None:
        gate = ConcurrencyGate(limit=1, max_waiting=1)
        gate.enter()
        gate.enter()

        with pytest.raises(QueueFullError):
            gate.enter()

    async def test_wait_returns_true_once_slot_is_granted(self) -> None:
        gate = ConcurrencyGate(limit=1, max_waiting=1)
        active, waiting = gate.enter(), gate.enter()

        assert await waiting.wait(0.01) is False
        asyncio.get_running_loop().call_later(0.01, gate.leave, active)
        assert await waiting.wait(1.0) is True


class TestRateLimiter:
    def test_blocks_after_limit_and_reports_seconds_until_retry(self) -> None:
        now = [100.0]
        limiter = RateLimiter(clock=lambda: now[0])
        rule = RateRule(limit=2, window_seconds=60.0)

        assert limiter.check("chat", "1.1.1.1", rule) == 0
        now[0] = 110.0
        assert limiter.check("chat", "1.1.1.1", rule) == 0
        now[0] = 120.0
        assert limiter.check("chat", "1.1.1.1", rule) == pytest.approx(40.0)

    def test_allows_again_after_window_and_keeps_clients_and_buckets_apart(self) -> None:
        now = [0.0]
        limiter = RateLimiter(clock=lambda: now[0])
        rule = RateRule(limit=1, window_seconds=10.0)

        assert limiter.check("chat", "a", rule) == 0
        assert limiter.check("chat", "a", rule) > 0
        assert limiter.check("chat", "b", rule) == 0
        assert limiter.check("embed", "a", rule) == 0
        now[0] = 10.5
        assert limiter.check("chat", "a", rule) == 0


def _request(peer: str, forwarded: str | None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "client": (peer, 1234), "headers": headers})


class TestClientAddress:
    def test_ignores_forwarded_header_without_trusted_proxy(self) -> None:
        assert client_address(_request("10.0.0.9", "6.6.6.6"), 0) == "10.0.0.9"

    def test_takes_entry_appended_by_outermost_trusted_proxy(self) -> None:
        request = _request("10.0.0.9", "6.6.6.6, 203.0.113.7, 172.16.0.1")

        assert client_address(request, 1) == "172.16.0.1"
        assert client_address(request, 2) == "203.0.113.7"

    def test_falls_back_to_peer_when_header_has_too_few_entries(self) -> None:
        assert client_address(_request("10.0.0.9", "203.0.113.7"), 2) == "10.0.0.9"


class TestReasoningSplitter:
    def test_passes_plain_text_through_as_content(self) -> None:
        splitter = ReasoningSplitter()

        pieces = splitter.feed("Halo <b>dunia</b>") + splitter.flush()

        assert pieces == [("content", "Halo <b>dunia</b>")]

    def test_splits_think_tags_that_are_cut_across_chunks(self) -> None:
        splitter = ReasoningSplitter()
        pieces: list[tuple[str, str]] = []
        for chunk in ("<th", "ink>menimbang pilihan yang ada</thi", "nk>Jawabannya 4"):
            pieces += splitter.feed(chunk)
        pieces += splitter.flush()

        assert joined(pieces, "reasoning") == "menimbang pilihan yang ada"
        assert joined(pieces, "content") == "Jawabannya 4"

    def test_drops_medgemma_markers_and_thought_label(self) -> None:
        splitter = ReasoningSplitter()

        pieces = splitter.feed("<unused94> thought\n1. Definisikan istilah.<unused95>Hipertensi adalah")
        pieces += splitter.flush()

        assert joined(pieces, "reasoning") == "1. Definisikan istilah."
        assert joined(pieces, "content") == "Hipertensi adalah"

    def test_flush_releases_held_text_that_only_resembled_a_tag(self) -> None:
        splitter = ReasoningSplitter()

        pieces = splitter.feed("a <") + splitter.feed("b") + splitter.feed(" c <thi") + splitter.flush()

        assert joined(pieces, "content") == "a <b c <thi"


class TestDocuments:
    def test_chunks_overlap_and_respect_size_limit(self) -> None:
        text = " ".join(f"Kalimat nomor {index} berisi keterangan tambahan." for index in range(120))

        result = chunk_text(text, max_chunks=100)

        assert len(result.chunks) > 3
        assert all(len(chunk) <= CHUNK_CHARS for chunk in result.chunks)
        assert result.chunks[1].split(".")[0] in result.chunks[0]
        assert not result.truncated

    def test_marks_document_truncated_when_chunk_limit_is_hit(self) -> None:
        text = " ".join(f"Kalimat nomor {index} berisi keterangan tambahan." for index in range(200))

        result = chunk_text(text, max_chunks=2)

        assert len(result.chunks) == 2
        assert result.truncated

    def test_hard_splits_text_without_sentence_breaks(self) -> None:
        result = chunk_text("x" * (CHUNK_CHARS * 2 + 10), max_chunks=10)

        assert [len(chunk) for chunk in result.chunks] == [CHUNK_CHARS, CHUNK_CHARS, 10]

    def test_extracts_and_normalizes_plain_text(self) -> None:
        payload = "\ufeffBaris   satu\r\n\r\n\r\n\r\nBaris dua\x00".encode()

        assert extract_text("catatan.TXT", payload) == "Baris satu\n\nBaris dua"

    def test_extracts_paragraphs_and_tables_from_docx(self) -> None:
        from docx import Document

        document = Document()
        document.add_paragraph("Bab satu membahas metode.")
        table = document.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text = "Akurasi"
        table.rows[0].cells[1].text = "0,91"
        buffer = io.BytesIO()
        document.save(buffer)

        text = extract_text("laporan.docx", buffer.getvalue())

        assert "Bab satu membahas metode." in text
        assert "Akurasi | 0,91" in text

    def test_extracts_text_from_pdf(self) -> None:
        assert "Halo dari PDF" in extract_text("berkas.pdf", minimal_pdf("Halo dari PDF"))

    @pytest.mark.parametrize(
        ("name", "payload", "fragment"),
        [
            ("virus.exe", b"MZ", "tidak didukung"),
            ("rusak.pdf", b"bukan pdf", "PDF rusak"),
            ("rusak.docx", b"bukan zip", "Word rusak"),
            ("kosong.txt", b"   \n ", "tidak berisi teks"),
        ],
    )
    def test_rejects_unreadable_files_with_clear_message(
        self, name: str, payload: bytes, fragment: str
    ) -> None:
        with pytest.raises(DocumentError, match=fragment):
            extract_text(name, payload)


class TestSettings:
    def test_requires_api_key(self) -> None:
        with pytest.raises(ConfigError, match="COMPUTEHUB_API_KEY"):
            Settings.from_env({})

    def test_reads_overrides_and_strips_trailing_slash(self) -> None:
        settings = Settings.from_env(
            {
                "COMPUTEHUB_API_KEY": " kunci ",
                "COMPUTEHUB_BASE_URL": "https://contoh.test/",
                "TRUSTED_PROXY_HOPS": "1",
                "CHAT_RATE_PER_MINUTE": "5",
            }
        )

        assert settings.api_key == "kunci"
        assert settings.base_url == "https://contoh.test"
        assert settings.trusted_proxy_hops == 1
        assert settings.chat_rate == RateRule(5, 60.0)

    @pytest.mark.parametrize("value", ["dua", "-1", "0"])
    def test_rejects_malformed_concurrency(self, value: str) -> None:
        with pytest.raises(ConfigError, match="MAX_CONCURRENCY"):
            Settings.from_env({"COMPUTEHUB_API_KEY": "k", "MAX_CONCURRENCY": value})


def minimal_pdf(text: str) -> bytes:
    """Build a one-page PDF that shows `text` in Helvetica."""
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref_at = len(output)
    output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        output += b"%010d 00000 n \n" % offset
    output += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref_at)
    return bytes(output)
