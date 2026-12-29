from __future__ import annotations

import asyncio
import io

import pytest
from starlette.requests import Request

from app import documents
from app.config import ConfigError, RateRule, Settings
from app.documents import CHUNK_CHARS, DocumentError, chunk_text, extract_text, extract_text_isolated
from app.extract_worker import MAX_TEXT_CHARS
from app.gate import ConcurrencyGate, QueueFullError
from app.ratelimit import RateLimiter, client_address
from app.reasoning import ReasoningSplitter
from app.streaming import GuardedStream, with_heartbeat
from app.upstream import UpstreamError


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

    def test_counts_ipv6_addresses_of_one_subscriber_as_one_client(self) -> None:
        limiter = RateLimiter(clock=lambda: 0.0)
        rule = RateRule(limit=1, window_seconds=60.0)

        assert limiter.check("chat", "2001:db8:1:2::aaaa", rule) == 0
        assert limiter.check("chat", "2001:db8:1:2:ffff::1", rule) > 0
        assert limiter.check("chat", "2001:db8:1:3::aaaa", rule) == 0

    def test_keeps_ipv4_clients_apart_when_written_in_ipv6_form(self) -> None:
        limiter = RateLimiter(clock=lambda: 0.0)
        rule = RateRule(limit=1, window_seconds=60.0)

        assert limiter.check("chat", "::ffff:203.0.113.7", rule) == 0
        assert limiter.check("chat", "::ffff:198.51.100.9", rule) == 0
        assert limiter.check("chat", "203.0.113.7", rule) > 0

    def test_forgets_idle_clients_once_the_table_grows(self) -> None:
        now = [0.0]
        limiter = RateLimiter(clock=lambda: now[0])
        rule = RateRule(limit=5, window_seconds=60.0)
        for index in range(5_001):
            limiter.check("chat", f"10.{index >> 16}.{(index >> 8) & 255}.{index & 255}", rule)

        now[0] = 2_000.0
        limiter.check("chat", "192.0.2.1", rule)

        assert limiter.tracked == 1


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

    def test_keeps_reasoning_that_merely_starts_with_the_word_thinking(self) -> None:
        splitter = ReasoningSplitter()

        pieces = splitter.feed("<think>Thinking Process:\n1. Baca soal.</think>Jawaban") + splitter.flush()

        assert joined(pieces, "reasoning") == "Thinking Process:\n1. Baca soal."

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


class TestIsolatedExtraction:
    def test_reads_file_in_child_process_and_cuts_overlong_text(self) -> None:
        payload = ("kata " * (MAX_TEXT_CHARS // 5 + 50)).encode()

        text, cut = extract_text_isolated("panjang.txt", payload)

        assert len(text) == MAX_TEXT_CHARS
        assert cut is True

    def test_reports_parser_errors_from_the_child(self) -> None:
        with pytest.raises(DocumentError, match="PDF rusak"):
            extract_text_isolated("rusak.pdf", b"bukan pdf")

    def test_child_gets_no_secrets_and_is_killed_after_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import subprocess

        seen: dict = {}

        def fake_run(command: list[str], **options: object) -> None:
            seen.update(options, command=command)
            raise subprocess.TimeoutExpired(command, 30.0)

        monkeypatch.setenv("COMPUTEHUB_API_KEY", "rahasia")
        monkeypatch.setattr(documents.subprocess, "run", fake_run)

        with pytest.raises(DocumentError, match="terlalu lama dibaca"):
            extract_text_isolated("lambat.pdf", b"%PDF-1.4")

        assert set(seen["env"]) == {"PATH", "PYTHONPATH"}
        assert seen["command"][-1] == ".pdf"
        assert seen["timeout"] == documents.EXTRACT_TIMEOUT_SECONDS

    def test_rejects_unsupported_extension_without_starting_a_child(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            documents.subprocess, "run", lambda *args, **options: pytest.fail("child started")
        )

        with pytest.raises(DocumentError, match="tidak didukung"):
            extract_text_isolated("skrip.sh; rm -rf", b"x")

    def test_refuses_docx_with_markup_that_expands_far_beyond_its_size(self) -> None:
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", b"<w:p/>" * 3_000_000)

        assert len(buffer.getvalue()) < 100_000
        with pytest.raises(DocumentError, match="terlalu besar setelah dibuka"):
            extract_text_isolated("bom.docx", buffer.getvalue())

    def test_child_that_exceeds_its_memory_limit_fails_with_a_clear_message(self) -> None:
        stream = b"BT /F1 12 Tf " + b"(a) Tj " * 6_000_000 + b"ET"
        pdf = minimal_pdf("x").replace(b"BT /F1 24 Tf 72 720 Td (x) Tj ET", stream)

        with pytest.raises(DocumentError, match="terlalu rumit"):
            extract_text_isolated("berat.pdf", pdf)


class TestGuardedStream:
    async def test_drops_client_that_stops_reading_and_closes_the_generator(self) -> None:
        closed = asyncio.Event()

        async def events():  # noqa: ANN202
            try:
                for index in range(1_000):
                    yield f"data: {index}\n\n".encode()
            finally:
                closed.set()

        bodies: list[bytes] = []

        async def send(message: dict) -> None:
            if message["type"] != "http.response.body":
                return
            bodies.append(message["body"])
            if len(bodies) == 2:
                await asyncio.Event().wait()

        async def receive() -> dict:
            await asyncio.Event().wait()
            return {}

        response = GuardedStream(events(), send_timeout_seconds=0.05, deadline_seconds=60.0)
        scope = {"type": "http", "asgi": {"spec_version": "2.4"}}

        await asyncio.wait_for(response(scope, receive, send), timeout=2.0)

        assert bodies == [b"data: 0\n\n", b"data: 1\n\n"]
        assert closed.is_set()

    async def test_ends_stream_that_outlives_its_deadline(self) -> None:
        async def events():  # noqa: ANN202
            while True:
                yield b"data: x\n\n"
                await asyncio.sleep(0.02)

        sent: list[dict] = []

        async def send(message: dict) -> None:
            sent.append(message)

        async def receive() -> dict:
            await asyncio.Event().wait()
            return {}

        response = GuardedStream(events(), send_timeout_seconds=1.0, deadline_seconds=0.1)

        await asyncio.wait_for(
            response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send), 2.0
        )

        assert 2 <= len(sent) < 40


class TestHeartbeat:
    async def test_marks_silence_without_losing_or_reordering_items(self) -> None:
        async def source():  # noqa: ANN202
            yield "a"
            await asyncio.sleep(0.12)
            yield "b"
            yield "c"

        items = [item async for item in with_heartbeat(source(), 0.03)]

        assert [item for item in items if item is not None] == ["a", "b", "c"]
        assert items[0] == "a"
        assert items[1:].count(None) >= 2

    async def test_passes_on_the_error_after_the_items_before_it(self) -> None:
        async def source():  # noqa: ANN202
            yield "a"
            raise UpstreamError("putus")

        seen: list[str | None] = []
        with pytest.raises(UpstreamError, match="putus"):
            async for item in with_heartbeat(source(), 1.0):
                seen.append(item)

        assert seen == ["a"]

    async def test_closing_early_closes_the_source(self) -> None:
        closed = asyncio.Event()

        async def source():  # noqa: ANN202
            try:
                yield "a"
                await asyncio.sleep(60)
            finally:
                closed.set()

        stream = with_heartbeat(source(), 0.02)
        assert await anext(stream) == "a"
        assert await anext(stream) is None
        await stream.aclose()

        assert closed.is_set()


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
                "EMBED_RATE_PER_MINUTE": "90",
                "DOCUMENT_RATE_PER_10_MINUTES": "30",
                "MAX_UPLOAD_MB": "4",
                "STREAM_DEADLINE_SECONDS": "280",
            }
        )

        assert settings.api_key == "kunci"
        assert settings.base_url == "https://contoh.test"
        assert settings.trusted_proxy_hops == 1
        assert settings.chat_rate == RateRule(5, 60.0)
        assert settings.embed_rate == RateRule(90, 60.0)
        assert settings.document_rate == RateRule(30, 600.0)
        assert settings.max_upload_bytes == 4 * 1024 * 1024
        assert settings.stream_deadline_seconds == 280.0

    def test_reads_frame_ancestors_and_refuses_values_that_could_inject_a_directive(self) -> None:
        allowed = Settings.from_env({"COMPUTEHUB_API_KEY": "k", "FRAME_ANCESTORS": "https://huggingface.co"})

        assert allowed.frame_ancestors == "https://huggingface.co"
        assert Settings.from_env({"COMPUTEHUB_API_KEY": "k"}).frame_ancestors == "'none'"
        for hostile in ("https://a.test; script-src *", "http://a.test", "*"):
            with pytest.raises(ConfigError, match="FRAME_ANCESTORS"):
                Settings.from_env({"COMPUTEHUB_API_KEY": "k", "FRAME_ANCESTORS": hostile})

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
