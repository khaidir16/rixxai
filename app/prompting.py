"""Build the message list that goes to the model."""

from __future__ import annotations

from collections.abc import Sequence

from app.catalog import ModelInfo, Persona
from app.schemas import ChatMessage, ContextItem

_CONTEXT_INTRO = (
    "Gunakan kutipan dokumen di bawah ini untuk menjawab pertanyaan. "
    "Tulis nomor kutipan seperti [1] setelah kalimat yang memakai isinya. "
    "Jika jawabannya tidak ada di kutipan, katakan bahwa dokumen tidak memuatnya."
)


def question_with_excerpts(question: str, context: Sequence[ContextItem]) -> str:
    """Put the excerpts in front of the question.

    Excerpts come from the client, so they stay in the user turn and never
    reach the system role, which carries the instructions of the persona.
    """
    if not context:
        return question
    excerpts = "\n\n".join(
        f"[{number}] ({item.source})\n{item.text}" for number, item in enumerate(context, start=1)
    )
    return f"{_CONTEXT_INTRO}\n\n{excerpts}\n\nPertanyaan: {question}"


def compose_messages(
    persona: Persona,
    model: ModelInfo,
    messages: Sequence[ChatMessage],
    context: Sequence[ContextItem],
) -> list[dict[str, str]]:
    history = [{"role": message.role, "content": message.content} for message in messages]
    question = question_with_excerpts(history[-1]["content"], context)
    if model.system_role:
        asked = {"role": "user", "content": question}
        return [{"role": "system", "content": persona.prompt}, *history[:-1], asked]
    wrapped = {"role": "user", "content": f"{persona.prompt}\n\n\n{question}"}
    return [*history[:-1], wrapped]
