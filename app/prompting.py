"""Build the message list that goes to the model."""

from __future__ import annotations

from collections.abc import Sequence

from app.catalog import ModelInfo, Persona
from app.schemas import ChatMessage, ContextItem

_CONTEXT_INTRO = (
    "Gunakan kutipan dokumen di bawah ini untuk menjawab pertanyaan pengguna. "
    "Tulis nomor kutipan seperti [1] setelah kalimat yang memakai isinya. "
    "Jika jawabannya tidak ada di kutipan, katakan bahwa dokumen tidak memuatnya."
)


def system_text(persona: Persona, context: Sequence[ContextItem]) -> str:
    if not context:
        return persona.prompt
    excerpts = "\n\n".join(
        f"[{number}] ({item.source})\n{item.text}" for number, item in enumerate(context, start=1)
    )
    return f"{persona.prompt}\n\n{_CONTEXT_INTRO}\n\n{excerpts}"


def compose_messages(
    persona: Persona,
    model: ModelInfo,
    messages: Sequence[ChatMessage],
    context: Sequence[ContextItem],
) -> list[dict[str, str]]:
    instruction = system_text(persona, context)
    history = [{"role": message.role, "content": message.content} for message in messages]
    if model.system_role:
        return [{"role": "system", "content": instruction}, *history]
    last = history[-1]
    wrapped = {"role": last["role"], "content": f"{instruction}\n\n\n{last['content']}"}
    return [*history[:-1], wrapped]
