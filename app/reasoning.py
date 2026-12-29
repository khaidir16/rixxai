"""Separate reasoning that a model writes inline from its answer."""

from __future__ import annotations

import re
from typing import Literal

Kind = Literal["reasoning", "content"]

_OPEN_TAGS = ("<think>", "<unused94>")
_CLOSE_TAGS = ("</think>", "<unused95>")
# MedGemma 1.5 writes the word "thought" right after its opening marker.
_LABEL = re.compile(r"^\s*(?:thought|thinking)[ \t]*(?:\n|\Z)", re.IGNORECASE)
_LABEL_PROBE_CHARS = 16


class ReasoningSplitter:
    """Label streamed text as reasoning or content.

    Text between an opening and a closing marker is reasoning. A marker may be
    cut across two chunks, so a trailing fragment that could start a marker is
    held back until the next chunk settles it.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._in_reasoning = False
        self._label_pending = False

    def feed(self, text: str) -> list[tuple[Kind, str]]:
        self._buffer += text
        return self._drain(final=False)

    def flush(self) -> list[tuple[Kind, str]]:
        return self._drain(final=True)

    def _drain(self, final: bool) -> list[tuple[Kind, str]]:
        pieces: list[tuple[Kind, str]] = []
        while self._buffer:
            tags = _CLOSE_TAGS if self._in_reasoning else _OPEN_TAGS
            index, tag = _find_first(self._buffer, tags)
            if index >= 0:
                self._emit(pieces, self._buffer[:index], settled=True)
                self._buffer = self._buffer[index + len(tag) :]
                self._in_reasoning = not self._in_reasoning
                self._label_pending = self._in_reasoning
                continue
            held = 0 if final else _partial_tag_length(self._buffer, tags)
            ready = self._buffer[: len(self._buffer) - held]
            if self._label_pending and not final and len(ready) < _LABEL_PROBE_CHARS:
                break
            self._emit(pieces, ready, settled=final)
            self._buffer = self._buffer[len(ready) :]
            break
        return pieces

    def _emit(self, pieces: list[tuple[Kind, str]], text: str, settled: bool) -> None:
        if self._in_reasoning and self._label_pending and (text or settled):
            text = _LABEL.sub("", text, count=1).lstrip("\n")
            self._label_pending = False
        if not text:
            return
        kind: Kind = "reasoning" if self._in_reasoning else "content"
        if pieces and pieces[-1][0] == kind:
            pieces[-1] = (kind, pieces[-1][1] + text)
        else:
            pieces.append((kind, text))


def _find_first(text: str, tags: tuple[str, ...]) -> tuple[int, str]:
    best_index, best_tag = -1, ""
    for tag in tags:
        index = text.find(tag)
        if index >= 0 and (best_index < 0 or index < best_index):
            best_index, best_tag = index, tag
    return best_index, best_tag


def _partial_tag_length(text: str, tags: tuple[str, ...]) -> int:
    """Return the length of the longest suffix of `text` that begins a tag."""
    longest = 0
    for tag in tags:
        for size in range(min(len(tag) - 1, len(text)), 0, -1):
            if text.endswith(tag[:size]):
                longest = max(longest, size)
                break
    return longest
