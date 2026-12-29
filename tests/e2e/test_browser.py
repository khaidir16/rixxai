"""Browser tests against the app with a fake gateway.

Run with: pytest -m e2e
"""

from __future__ import annotations

import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, Route, expect

from app.config import RateRule, Settings
from app.main import create_app
from tests.e2e.fake_gateway import make_handler

pytestmark = pytest.mark.e2e

ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts"
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
QUESTION = "Ringkas konsep normalisasi basis data"


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict) -> dict:
    # Software WebGL, so that the backdrop shader runs in a headless browser.
    args = ["--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader"]
    return {**browser_type_launch_args, "args": args}


@pytest.fixture(scope="session")
def base_url() -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = Settings(
        api_key="fake",
        base_url="https://gateway.test",
        max_concurrency=1,
        chat_rate=RateRule(500, 60.0),
        embed_rate=RateRule(500, 60.0),
        document_rate=RateRule(500, 60.0),
    )
    app = create_app(settings, transport=httpx.MockTransport(make_handler(delay=0.03)))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("server uji tidak mau menyala")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def open_app(context: BrowserContext, base_url: str) -> tuple[Page, list[str]]:
    """Open the app and collect console errors, page errors, and CSP violations."""
    page = context.new_page()
    problems: list[str] = []
    page.on("console", lambda message: problems.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(base_url)
    expect(page.locator("body")).to_have_class(re.compile("is-ready"))
    return page, problems


@pytest.fixture
def desktop(browser: Browser, base_url: str) -> Iterator[tuple[Page, list[str]]]:
    context = browser.new_context(viewport=DESKTOP, color_scheme="dark")
    page, problems = open_app(context, base_url)
    yield page, problems
    context.close()
    assert problems == []


def send(page: Page, text: str) -> None:
    page.fill("#composer-input", text)
    page.keyboard.press("Enter")


def test_suggestion_starts_a_conversation_that_survives_a_reload(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    expect(page.locator(".greeting")).to_contain_text("Mau bahas apa hari ini?")

    page.locator(".suggestion").first.click()

    answer = page.locator(".msg-ai").last
    expect(answer).to_have_attribute("data-state", "done", timeout=20_000)
    expect(answer.locator(".prose h2")).to_have_text("Tiga bentuk normal")
    expect(answer.locator(".prose table td").first).to_have_text("1NF")
    expect(answer.locator(".code .hljs-keyword").first).to_have_text("SELECT")
    expect(answer.locator(".msg-meta")).to_have_text("58 token/dtk")
    expect(page.locator(".history-item")).to_have_count(1)

    page.reload()
    expect(page.locator(".greeting")).to_be_visible()
    page.locator(".history-open").click()

    expect(page.locator(".msg-user .bubble")).to_contain_text("supervised")
    expect(page.locator(".msg-ai .prose h2")).to_have_text("Tiga bentuk normal")


def test_stop_keeps_the_partial_answer(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    send(page, QUESTION)
    answer = page.locator(".msg-ai").last
    expect(answer).to_have_attribute("data-state", "streaming", timeout=10_000)
    expect(page.locator("#send")).to_have_attribute("aria-label", "Hentikan jawaban")

    page.click("#send")

    expect(answer).to_have_attribute("data-state", "stopped")
    expect(answer.locator(".prose")).to_contain_text("Berikut")
    expect(answer.locator(".msg-meta")).to_have_text("Dihentikan")
    expect(page.locator("#send")).to_have_attribute("aria-label", "Kirim pesan")


def test_reasoning_model_is_picked_by_keyboard_and_shows_its_reasoning(
    desktop: tuple[Page, list[str]],
) -> None:
    page, _ = desktop
    page.click("#model-pill")
    page.get_by_role("option", name=re.compile("Qwen 3.6")).focus()
    page.keyboard.press("Enter")
    expect(page.locator("#model-pill-label")).to_have_text("Qwen 3.6")

    send(page, QUESTION)

    answer = page.locator(".msg-ai").last
    expect(answer).to_have_attribute("data-state", "done", timeout=20_000)
    expect(answer.locator(".msg-model")).to_have_text("Qwen 3.6")
    answer.locator(".reasoning summary").click()
    expect(answer.locator(".reasoning-body")).to_contain_text("Pengguna meminta ringkasan")


def test_gateway_failure_shows_a_notice_and_retry_answers_again(desktop: tuple[Page, list[str]]) -> None:
    page, problems = desktop
    send(page, "tolong gagal")

    notice = page.locator(".msg-ai .notice")
    expect(notice).to_contain_text("Server AI sedang bermasalah", timeout=10_000)
    expect(notice).not_to_contain_text("boom")

    notice.get_by_role("button", name="Coba lagi").click()

    expect(page.locator(".msg-ai .notice")).to_contain_text("Server AI sedang bermasalah", timeout=10_000)
    expect(page.locator(".msg-ai")).to_have_count(1)
    problems.clear()


def test_uploaded_document_is_searched_and_cited(desktop: tuple[Page, list[str]], tmp_path: Path) -> None:
    page, _ = desktop
    notes = tmp_path / "catatan-banjir.txt"
    notes.write_text("Curah hujan Makassar memuncak pada Januari. " * 40, encoding="utf-8")

    page.set_input_files("#file-input", str(notes))

    expect(page.locator(".chip:not(.is-busy) .chip-name")).to_have_text("catatan-banjir.txt", timeout=10_000)
    expect(page.locator("#docs-count")).to_have_text("1")

    send(page, "Kapan curah hujan memuncak?")

    answer = page.locator(".msg-ai").last
    expect(answer).to_have_attribute("data-state", "done", timeout=20_000)
    expect(answer.locator(".source").first).to_contain_text("catatan-banjir.txt")
    answer.locator(".source").first.click()
    expect(answer.locator(".source-excerpt")).to_contain_text("Curah hujan Makassar")

    page.click("#open-docs")
    sheet = page.locator("dialog.sheet")
    expect(sheet.locator(".doc-name")).to_have_text("catatan-banjir.txt")
    sheet.get_by_role("switch").click()
    expect(page.locator("#doc-chips .chip")).to_have_count(0)

    sheet.get_by_role("switch").focus()
    page.keyboard.press("Space")
    expect(sheet).to_be_visible()
    expect(sheet.get_by_role("switch")).to_have_attribute("aria-checked", "true")
    expect(sheet.get_by_role("switch")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#open-docs")).to_be_focused()


def test_rejects_unsupported_upload_with_a_message(desktop: tuple[Page, list[str]], tmp_path: Path) -> None:
    page, _ = desktop
    picture = tmp_path / "foto.png"
    picture.write_bytes(b"\x89PNG")

    page.set_input_files("#file-input", str(picture))

    expect(page.locator(".toast.is-error")).to_contain_text("foto.png tidak didukung")
    expect(page.locator("#doc-chips .chip")).to_have_count(0)


def test_hostile_markup_in_an_answer_is_shown_as_text(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    send(page, "uji xss")

    answer = page.locator(".msg-ai").last
    expect(answer).to_have_attribute("data-state", "done", timeout=20_000)
    prose = answer.locator(".prose")
    expect(prose).to_contain_text("<script>window.__xss=1</script>")
    expect(prose.locator("img, script")).to_have_count(0)
    expect(prose.get_by_text("tautan jahat")).not_to_have_attribute("href", re.compile("."))
    good = prose.get_by_role("link", name="tautan baik")
    expect(good).to_have_attribute("rel", "noopener noreferrer nofollow")
    assert page.evaluate("window.__xss") is None


def test_second_visitor_sees_queue_position_while_the_only_slot_is_busy(
    browser: Browser, base_url: str
) -> None:
    first_context = browser.new_context(viewport=DESKTOP)
    second_context = browser.new_context(viewport=DESKTOP)
    first, first_problems = open_app(first_context, base_url)
    second, second_problems = open_app(second_context, base_url)

    send(first, QUESTION)
    expect(first.locator(".msg-ai")).to_have_attribute("data-state", "streaming", timeout=10_000)
    send(second, QUESTION)

    expect(second.locator(".status-text")).to_have_text("Menunggu giliran, antrean ke-1", timeout=10_000)
    expect(second.locator(".msg-ai")).to_have_attribute("data-state", "done", timeout=40_000)
    first_context.close()
    second_context.close()
    assert first_problems == second_problems == []


def test_history_can_be_renamed_deleted_and_restored(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    send(page, QUESTION)
    expect(page.locator(".msg-ai")).to_have_attribute("data-state", "done", timeout=20_000)
    item = page.locator(".history-item")

    item.hover()
    item.get_by_role("button", name=re.compile("Ganti nama")).click()
    page.locator(".history-rename").fill("Catatan basis data")
    page.keyboard.press("Enter")
    expect(item.locator(".history-open")).to_have_text("Catatan basis data")

    item.hover()
    item.get_by_role("button", name=re.compile("Hapus")).click()
    expect(page.locator(".history-item")).to_have_count(0)
    expect(page.locator(".greeting")).to_be_visible()

    page.locator(".toast").get_by_role("button", name="Urungkan").click()
    expect(page.locator(".history-open")).to_have_text("Catatan basis data")


def test_deleting_a_conversation_stops_its_answer_and_undo_restores_it_as_stopped(
    desktop: tuple[Page, list[str]],
) -> None:
    page, _ = desktop
    send(page, QUESTION)
    expect(page.locator(".msg-ai")).to_have_attribute("data-state", "streaming", timeout=10_000)

    item = page.locator(".history-item")
    item.hover()
    item.get_by_role("button", name=re.compile("Hapus")).click()

    expect(page.locator("#send")).to_have_attribute("aria-label", "Kirim pesan")
    page.locator(".toast").get_by_role("button", name="Urungkan").click()
    page.locator(".history-open").click()
    expect(page.locator(".msg-ai")).to_have_attribute("data-state", "stopped")


def test_recovers_when_the_first_connection_attempt_fails(desktop: tuple[Page, list[str]]) -> None:
    page, problems = desktop
    attempts: list[int] = []

    def drop_first(route: Route) -> None:
        attempts.append(1)
        if len(attempts) == 1:
            route.abort("connectionreset")
        else:
            route.continue_()

    page.route("**/api/chat", drop_first)
    send(page, QUESTION)

    expect(page.locator(".msg-ai").last).to_have_attribute("data-state", "done", timeout=20_000)
    assert len(attempts) == 2
    # The browser itself logs the dropped attempt.
    problems.clear()


def test_theme_choice_persists(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")

    page.click("#theme-toggle")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    page.reload()

    expect(page.locator("html")).to_have_attribute("data-theme", "light")


def test_phone_layout_keeps_history_in_a_drawer_and_fits_the_screen(browser: Browser, base_url: str) -> None:
    context = browser.new_context(viewport=PHONE, color_scheme="dark", has_touch=True, is_mobile=True)
    page, problems = open_app(context, base_url)

    expect(page.locator("#sidebar")).not_to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.click("#sidebar-open")
    expect(page.locator("#sidebar")).to_be_visible()
    page.click("#scrim", position={"x": 370, "y": 400})
    expect(page.locator("#sidebar")).not_to_be_visible()

    page.fill("#composer-input", QUESTION)
    page.click("#send")
    expect(page.locator(".msg-ai")).to_have_attribute("data-state", "done", timeout=20_000)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    wide = page.evaluate(
        "[...document.querySelectorAll('.messages *')]"
        ".filter(e => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('pre, .table-wrap'))"
        ".length"
    )
    assert wide == 0

    page.set_viewport_size({"width": 320, "height": 640})
    page.click("#new-chat-top")
    expect(page.locator(".greeting")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    context.close()
    assert problems == []


def test_pure_modules(desktop: tuple[Page, list[str]]) -> None:
    page, _ = desktop
    result = page.evaluate(
        """async () => {
          const { createSseParser } = await import('/js/sse.js');
          const { searchChunks, decodeVector, packVectors } = await import('/js/rag.js');
          const { roundedRectEdge } = await import('/js/fx/lens.js');
          const { periodLabel, titleFrom, formatBytes } = await import('/js/format.js');
          const { settlePartial } = await import('/js/markdown.js');
          const events = [];
          const parser = createSseParser((event, data) => events.push([event, data]));
          parser.feed('event: content\\ndata: {"text":"Ha');
          parser.feed('lo"}\\n\\nevent: done\\r\\ndata: {}\\r\\n\\r\\n');
          const encode = (values) =>
            btoa(String.fromCharCode(...new Uint8Array(new Float32Array(values).buffer)));
          const doc = { id: 'd', name: 'a.txt', dim: 2, chunks: ['utara', 'timur', 'serong'],
                        vectors: packVectors([encode([1, 0]), encode([0, 1]), encode([0.6, 0.8])], 2) };
          const matches = searchChunks(decodeVector(encode([0, 1])), [doc, { ...doc, dim: 3 }], 2);
          const now = new Date(2026, 11, 29, 12);
          return {
            events,
            matches: matches.map((match) => [match.text, Number(match.score.toFixed(2))]),
            center: roundedRectEdge(50, 50, 100, 100, 20),
            edge: roundedRectEdge(0.5, 50, 100, 100, 20),
            corner: roundedRectEdge(5.86, 5.86, 100, 100, 20).map((value) => Number(value.toFixed(2))),
            periods: [now.getTime(), now.getTime() - 86400000, now.getTime() - 3 * 86400000, 0]
              .map((time) => periodLabel(time, now)),
            title: titleFrom(
              '  Baris pertama yang sangat panjang sekali melebihi lima puluh dua karakter\\nbaris dua'),
            sizes: [formatBytes(900), formatBytes(4096), formatBytes(1572864)],
            partial: ['1. **1NF', 'kata *', 'selesai **tebal**', '```py\\na = 2 **'].map(settlePartial),
          };
        }"""
    )

    assert result["events"] == [["content", '{"text":"Halo"}'], ["done", "{}"]]
    assert result["matches"] == [["timur", 1.0], ["serong", 0.8]]
    assert result["center"] == [50, 0, 1]
    assert result["edge"] == [0.5, -1, 0]
    assert result["corner"] == [0.0, -0.71, -0.71]
    assert result["periods"] == ["Hari ini", "Kemarin", "7 hari terakhir", "Lebih lama"]
    assert result["title"] == "Baris pertama yang sangat panjang sekali melebihi…"
    assert result["sizes"] == ["900 B", "4 KB", "1,5 MB"]
    assert result["partial"] == ["1. **1NF**", "kata ", "selesai **tebal**", "```py\na = 2 **"]


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize(("label", "viewport"), [("1440x900", DESKTOP), ("390x844", PHONE)])
def test_capture_screens(browser: Browser, base_url: str, theme: str, label: str, viewport: dict) -> None:
    """Save screenshots of the main states for visual review."""
    ARTIFACTS.mkdir(exist_ok=True)
    phone = viewport is PHONE
    context = browser.new_context(viewport=viewport, color_scheme=theme, is_mobile=phone, has_touch=phone)
    page, problems = open_app(context, base_url)
    page.wait_for_timeout(1800)
    page.screenshot(path=ARTIFACTS / f"{label}-{theme}-1-welcome.png")

    page.click("#persona-pill")
    page.wait_for_timeout(700)
    page.screenshot(path=ARTIFACTS / f"{label}-{theme}-2-picker.png")
    page.keyboard.press("Escape")

    page.fill("#composer-input", QUESTION)
    page.click("#send")
    page.wait_for_timeout(700)
    page.screenshot(path=ARTIFACTS / f"{label}-{theme}-3-answering.png")
    expect(page.locator(".msg-ai")).to_have_attribute("data-state", "done", timeout=30_000)
    page.wait_for_timeout(700)
    page.screenshot(path=ARTIFACTS / f"{label}-{theme}-4-done.png")

    if phone:
        page.click("#sidebar-open")
        page.wait_for_timeout(700)
        page.screenshot(path=ARTIFACTS / f"{label}-{theme}-5-drawer.png")
    else:
        page.click("#open-docs")
        page.wait_for_timeout(700)
        page.screenshot(path=ARTIFACTS / f"{label}-{theme}-5-documents.png")
    context.close()
    assert problems == []
