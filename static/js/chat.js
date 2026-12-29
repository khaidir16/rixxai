/** Runs one answer at a time: retrieval, streaming, stopping, and saving. */

import { ApiError, embedTexts, streamChat } from './api.js';
import { decodeVector, searchChunks } from './rag.js';
import * as store from './store.js';

const SAVE_EVERY_MS = 2000;
const HISTORY_MARGIN_CHARS = 2000;

/**
 * @typedef {import('./ui/messages.js').LiveView & { conversationId: string, controller: AbortController }} Run
 */

/** @type {Run | null} */
let run = null;
/** @type {Map<string, Set<(payload?: any) => void>>} */
const listeners = new Map();

/**
 * @param {'busy' | 'live' | 'settled' | 'notice'} event
 * @param {(payload?: any) => void} listener
 */
export function onChat(event, listener) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event)?.add(listener);
}

/**
 * @param {string} event
 * @param {unknown} [payload]
 */
function emit(event, payload) {
  for (const listener of listeners.get(event) ?? []) listener(payload);
}

export const isBusy = () => run !== null;

/** @returns {Run | null} */
export const currentRun = () => run;

export function stop() {
  run?.controller.abort();
}

/**
 * Pick the newest messages that fit the limits of the server.
 * @param {store.Message[]} messages Messages before the pending answer.
 * @returns {{ role: string, content: string }[]}
 */
export function buildHistory(messages) {
  const limits = store.config().limits;
  const budget = limits.max_conversation_chars - HISTORY_MARGIN_CHARS;
  /** @type {{ role: string, content: string }[]} */
  const history = [];
  let used = 0;
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (!message.content || message.state === 'error') continue;
    const content = message.content.slice(0, limits.max_message_chars);
    if (history.length >= limits.max_messages || used + content.length > budget) break;
    used += content.length;
    history.unshift({ role: message.role, content });
  }
  return history;
}

/**
 * Find the document excerpts closest to the question.
 * @param {string} question
 * @param {string[]} docIds
 * @param {AbortSignal} signal
 * @returns {Promise<store.Source[]>}
 */
async function retrieve(question, docIds, signal) {
  const attached = store.documents().filter((document) => docIds.includes(document.id));
  if (attached.length === 0) return [];
  const limits = store.config().limits;
  try {
    const { vectors } = await embedTexts([question.slice(0, 2000)], signal);
    return searchChunks(decodeVector(vectors[0]), attached, limits.max_context_items).map((match) => ({
      name: match.source,
      text: match.text.slice(0, limits.max_context_chars),
    }));
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    emit('notice', 'Dokumen tidak bisa dicari, jadi pertanyaan ini dijawab tanpa dokumen.');
    return [];
  }
}

/**
 * @param {store.Conversation} conversation
 * @param {store.Message} answer
 */
async function answerInto(conversation, answer) {
  const controller = new AbortController();
  /** @type {Run} */
  const current = {
    conversationId: conversation.id,
    messageId: answer.id,
    controller,
    phase: 'loading',
    position: 0,
    content: '',
    reasoning: '',
    startedAt: Date.now(),
  };
  run = current;
  emit('busy', true);
  emit('live', current);

  let savedAt = Date.now();
  const touch = () => {
    emit('live', current);
    if (Date.now() - savedAt < SAVE_EVERY_MS) return;
    savedAt = Date.now();
    store.updateMessage(conversation.id, answer.id, { content: current.content, reasoning: current.reasoning });
  };

  const earlier = conversation.messages.slice(0, -1);
  const question = earlier.at(-1)?.content ?? '';
  const { persona, model, docIds } = store.selection();
  /** @type {store.Source[]} */
  let sources = [];
  try {
    sources = await retrieve(question, docIds, controller.signal);
    const usage = await streamChat(
      {
        model: model.id,
        persona: persona.id,
        messages: buildHistory(earlier),
        context: sources.map((source) => ({ source: source.name, text: source.text })),
      },
      {
        onQueued: (position) => {
          current.phase = 'queued';
          current.position = position;
          touch();
        },
        onStart: () => {
          current.phase = 'loading';
          touch();
        },
        onReasoning: (text) => {
          current.phase = 'reasoning';
          current.reasoning += text;
          touch();
        },
        onContent: (text) => {
          current.phase = 'writing';
          current.content += text;
          touch();
        },
      },
      controller.signal,
    );
    store.updateMessage(conversation.id, answer.id, {
      content: current.content,
      reasoning: current.reasoning,
      state: 'done',
      usage,
      sources,
    });
  } catch (error) {
    const aborted = error instanceof DOMException && error.name === 'AbortError';
    store.updateMessage(conversation.id, answer.id, {
      content: current.content,
      reasoning: current.reasoning,
      sources,
      state: aborted ? 'stopped' : 'error',
      error: aborted
        ? undefined
        : error instanceof ApiError
          ? error.message
          : 'Jawaban gagal dibuat. Coba lagi.',
    });
  } finally {
    run = null;
    emit('busy', false);
    emit('settled', { conversationId: conversation.id, messageId: answer.id });
  }
}

/**
 * @param {string} text
 * @returns {{ conversation: store.Conversation, created: boolean } | null}
 */
export function send(text) {
  if (run) return null;
  const { conversation, answer, created } = store.startExchange(text);
  void answerInto(conversation, answer);
  return { conversation, created };
}

/** @returns {store.Conversation | null} */
export function regenerate() {
  const active = store.activeConversation();
  if (run || !active) return null;
  const restarted = store.restartAnswer(active.id);
  if (!restarted) return null;
  void answerInto(restarted.conversation, restarted.answer);
  return restarted.conversation;
}
