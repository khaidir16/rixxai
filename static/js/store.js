/** App state: configuration, conversations, documents, and the current selection. */

import { fetchConfig } from './api.js';
import { openStorage } from './db.js';
import { newId, titleFrom } from './format.js';

/**
 * @typedef {{ name: string, text: string }} Source
 * @typedef {Object} Message
 * @property {string} id
 * @property {'user' | 'assistant'} role
 * @property {string} content
 * @property {string} [reasoning]
 * @property {string} [model]
 * @property {'pending' | 'done' | 'stopped' | 'error'} [state]
 * @property {string} [error]
 * @property {Record<string, number>} [usage]
 * @property {Source[]} [sources]
 * @property {number} createdAt
 *
 * @typedef {Object} Conversation
 * @property {string} id
 * @property {string} title
 * @property {string} persona
 * @property {string} model
 * @property {string[]} docIds
 * @property {Message[]} messages
 * @property {number} createdAt
 * @property {number} updatedAt
 *
 * @typedef {Object} StoredDocument
 * @property {string} id
 * @property {string} name
 * @property {number} size
 * @property {number} dim
 * @property {string[]} chunks
 * @property {Float32Array} vectors
 * @property {boolean} truncated
 * @property {number} createdAt
 *
 * @typedef {{ persona: string, model: string, docIds: string[] }} Selection
 */

const PREFS_KEY = 'rixxai.prefs';

/** @type {Map<string, Set<(payload?: any) => void>>} */
const listeners = new Map();

const state = {
  /** @type {any} */
  config: null,
  /** @type {import('./db.js').Storage | null} */
  storage: null,
  /** @type {Conversation[]} */
  conversations: [],
  /** @type {StoredDocument[]} */
  documents: [],
  /** @type {string | null} */
  activeId: null,
  /** @type {Selection} */
  draft: { persona: '', model: '', docIds: [] },
};

/**
 * @param {string} event
 * @param {(payload?: any) => void} listener
 * @returns {() => void} unsubscribe
 */
export function on(event, listener) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event)?.add(listener);
  return () => listeners.get(event)?.delete(listener);
}

/**
 * @param {string} event
 * @param {unknown} [payload]
 */
function emit(event, payload) {
  for (const listener of listeners.get(event) ?? []) listener(payload);
}

function readPrefs() {
  try {
    return JSON.parse(localStorage.getItem(PREFS_KEY) ?? '{}') ?? {};
  } catch {
    return {};
  }
}

/** @param {Record<string, unknown>} patch */
export function writePrefs(patch) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({ ...readPrefs(), ...patch }));
  } catch {
    // Storage can be full or disabled. Preferences then last for this visit only.
  }
}

/** @returns {Record<string, any>} */
export function prefs() {
  return readPrefs();
}

export async function init() {
  const [config, storage] = await Promise.all([fetchConfig(), openStorage()]);
  if (config.models.length === 0 || config.personas.length === 0) {
    throw new Error('Server AI belum menyediakan model untuk dipakai.');
  }
  const [conversations, documents] = await Promise.all([
    storage.getAll('conversations'),
    storage.getAll('documents'),
  ]);
  state.config = config;
  state.storage = storage;
  state.conversations = conversations.map(repairConversation);
  state.documents = documents;
  const saved = readPrefs();
  const persona = findPersona(saved.persona) ?? config.personas[0];
  const model = findModel(saved.model) ?? findModel(persona.model) ?? config.models[0];
  state.draft = { persona: persona.id, model: model.id, docIds: [] };
}

/**
 * An answer that was still streaming when the tab closed is kept as stopped.
 * @param {Conversation} conversation
 * @returns {Conversation}
 */
function repairConversation(conversation) {
  const messages = conversation.messages.map((message) =>
    message.state === 'pending' ? { ...message, state: /** @type {const} */ ('stopped') } : message,
  );
  return { ...conversation, messages, docIds: conversation.docIds ?? [] };
}

export const config = () => state.config;
export const documents = () => state.documents;
export const isPersistent = () => state.storage?.persistent ?? false;

/** @param {string | undefined} id */
export function findPersona(id) {
  return state.config?.personas.find((/** @type {any} */ persona) => persona.id === id);
}

/** @param {string | undefined} id */
export function findModel(id) {
  return state.config?.models.find((/** @type {any} */ model) => model.id === id);
}

/** @returns {Conversation[]} newest first */
export function conversations() {
  return [...state.conversations].sort((a, b) => b.updatedAt - a.updatedAt);
}

/** @returns {Conversation | null} */
export function activeConversation() {
  return state.conversations.find((conversation) => conversation.id === state.activeId) ?? null;
}

/**
 * @param {string} id
 * @returns {Conversation | null}
 */
export function conversationById(id) {
  return state.conversations.find((conversation) => conversation.id === id) ?? null;
}

/** Persona, model, and attached documents of the open conversation or of the next new one. */
export function selection() {
  const active = activeConversation();
  const source = active ?? state.draft;
  const persona = findPersona(source.persona) ?? state.config.personas[0];
  const model = findModel(source.model) ?? findModel(persona.model) ?? state.config.models[0];
  const known = new Set(state.documents.map((document) => document.id));
  return { persona, model, docIds: source.docIds.filter((id) => known.has(id)) };
}

/** @param {Conversation} conversation */
async function persist(conversation) {
  try {
    await state.storage?.put('conversations', conversation);
  } catch {
    emit('storage-error');
  }
}

/**
 * @param {Conversation} next
 * @param {{ save?: boolean }} [options]
 */
function replaceConversation(next, { save = true } = {}) {
  state.conversations = state.conversations.map((conversation) =>
    conversation.id === next.id ? next : conversation,
  );
  if (save) void persist(next);
}

/** @param {Partial<Selection>} patch */
function patchSelection(patch) {
  const active = activeConversation();
  if (active) replaceConversation({ ...active, ...patch });
  else state.draft = { ...state.draft, ...patch };
  emit('selection');
}

/** @param {string | null} id */
export function selectConversation(id) {
  if (id === state.activeId) return;
  state.activeId = id;
  if (id === null) state.draft = { ...state.draft, docIds: [] };
  emit('active');
  emit('selection');
}

/** @param {string} personaId */
export function setPersona(personaId) {
  const persona = findPersona(personaId);
  if (!persona) return;
  const model = findModel(persona.model) ?? selection().model;
  patchSelection({ persona: persona.id, model: model.id });
  writePrefs({ persona: persona.id, model: model.id });
}

/** @param {string} modelId */
export function setModel(modelId) {
  if (!findModel(modelId)) return;
  patchSelection({ model: modelId });
  writePrefs({ model: modelId });
}

/**
 * @param {string} documentId
 * @param {boolean} attached
 */
export function setDocumentAttached(documentId, attached) {
  const current = selection().docIds.filter((id) => id !== documentId);
  patchSelection({ docIds: attached ? [...current, documentId] : current });
}

/**
 * Store a document and attach it to the conversation that was open when its
 * upload began. `conversationId` is null when that was a new, unsaved chat.
 * @param {Omit<StoredDocument, 'id' | 'createdAt'>} input
 * @param {string | null} conversationId
 * @returns {Promise<StoredDocument>}
 */
export async function addDocument(input, conversationId) {
  const document = { ...input, id: newId(), createdAt: Date.now() };
  await state.storage?.put('documents', document);
  state.documents = [document, ...state.documents];
  const target = conversationId === null ? null : conversationById(conversationId);
  if (target && target.id !== state.activeId) {
    replaceConversation({ ...target, docIds: [...target.docIds, document.id] });
  } else if (target || conversationId === null) {
    setDocumentAttached(document.id, true);
  }
  emit('documents');
  return document;
}

/** @param {string} documentId */
export async function removeDocument(documentId) {
  state.documents = state.documents.filter((document) => document.id !== documentId);
  emit('documents');
  emit('selection');
  try {
    await state.storage?.remove('documents', documentId);
  } catch {
    emit('storage-error');
  }
}

/**
 * Add a question and an empty answer to the open conversation, creating the
 * conversation when the question is the first one.
 * @param {string} text
 * @returns {{ conversation: Conversation, answer: Message, created: boolean }}
 */
export function startExchange(text) {
  const now = Date.now();
  const current = selection();
  /** @type {Message} */
  const question = { id: newId(), role: 'user', content: text, createdAt: now };
  /** @type {Message} */
  const answer = {
    id: newId(),
    role: 'assistant',
    content: '',
    model: current.model.id,
    state: 'pending',
    createdAt: now,
  };
  const active = activeConversation();
  if (active) {
    const conversation = { ...active, messages: [...active.messages, question, answer], updatedAt: now };
    replaceConversation(conversation);
    emit('conversations');
    return { conversation, answer, created: false };
  }
  /** @type {Conversation} */
  const conversation = {
    id: newId(),
    title: titleFrom(text),
    persona: current.persona.id,
    model: current.model.id,
    docIds: current.docIds,
    messages: [question, answer],
    createdAt: now,
    updatedAt: now,
  };
  state.conversations = [conversation, ...state.conversations];
  state.activeId = conversation.id;
  state.draft = { ...state.draft, docIds: [] };
  void persist(conversation);
  emit('conversations', { added: conversation.id });
  return { conversation, answer, created: true };
}

/**
 * Replace the last answer of a conversation with a fresh empty one.
 * @param {string} conversationId
 * @returns {{ conversation: Conversation, answer: Message } | null}
 */
export function restartAnswer(conversationId) {
  const conversation = conversationById(conversationId);
  const last = conversation?.messages.at(-1);
  if (!conversation || last?.role !== 'assistant') return null;
  const current = selection();
  /** @type {Message} */
  const answer = {
    id: newId(),
    role: 'assistant',
    content: '',
    model: current.model.id,
    state: 'pending',
    createdAt: Date.now(),
  };
  const next = { ...conversation, messages: [...conversation.messages.slice(0, -1), answer], updatedAt: Date.now() };
  replaceConversation(next);
  return { conversation: next, answer };
}

/**
 * @param {string} conversationId
 * @param {string} messageId
 * @param {Partial<Message>} patch
 * @param {{ save?: boolean }} [options]
 */
export function updateMessage(conversationId, messageId, patch, options) {
  const conversation = conversationById(conversationId);
  if (!conversation) return;
  const messages = conversation.messages.map((message) =>
    message.id === messageId ? { ...message, ...patch } : message,
  );
  replaceConversation({ ...conversation, messages }, options);
}

/**
 * @param {string} conversationId
 * @param {string} title
 */
export function renameConversation(conversationId, title) {
  const conversation = conversationById(conversationId);
  const clean = title.trim().slice(0, 80);
  if (!conversation || !clean || clean === conversation.title) return;
  replaceConversation({ ...conversation, title: clean });
  emit('conversations');
}

/**
 * @param {string} conversationId
 * @returns {Promise<Conversation | null>} the removed conversation, for undo
 */
export async function deleteConversation(conversationId) {
  const conversation = conversationById(conversationId);
  if (!conversation) return null;
  state.conversations = state.conversations.filter((item) => item.id !== conversationId);
  if (state.activeId === conversationId) {
    state.activeId = null;
    emit('active');
    emit('selection');
  }
  emit('conversations');
  try {
    await state.storage?.remove('conversations', conversationId);
  } catch {
    emit('storage-error');
  }
  return conversation;
}

/** @param {Conversation} conversation */
export function restoreConversation(conversation) {
  if (conversationById(conversation.id)) return;
  const repaired = repairConversation(conversation);
  state.conversations = [repaired, ...state.conversations];
  void persist(repaired);
  emit('conversations', { added: conversation.id });
}
