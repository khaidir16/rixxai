/** Calls to the RixxAI backend. */

import { createSseParser } from './sse.js';

export class ApiError extends Error {
  /**
   * @param {string} message
   * @param {number} [status]
   */
  constructor(message, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const RETRY_DELAY_MS = 800;
const OFFLINE = 'Tidak bisa terhubung ke server. Periksa koneksi internet lalu coba lagi.';

/**
 * @param {RequestInfo} input
 * @param {RequestInit} [init]
 * @param {number} [retries] Further attempts after a failed connection.
 * @returns {Promise<Response>}
 */
async function request(input, init, retries = 1) {
  try {
    return await fetch(input, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    if (retries <= 0) throw new ApiError(OFFLINE);
    // Phones drop idle connections in the background, and the first request after that fails.
    await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
    init?.signal?.throwIfAborted();
    return request(input, init, retries - 1);
  }
}

/**
 * @param {Response} response
 * @returns {Promise<any>}
 */
async function unwrap(response) {
  /** @type {{ success?: boolean, data?: unknown, error?: string } | null} */
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok || !body?.success) {
    throw new ApiError(body?.error || `Server membalas galat ${response.status}.`, response.status);
  }
  return body.data;
}

export async function fetchConfig() {
  return unwrap(await request('/api/config'));
}

/**
 * @param {string[]} texts
 * @param {AbortSignal} [signal]
 * @returns {Promise<{ dim: number, vectors: string[] }>}
 */
export async function embedTexts(texts, signal) {
  const response = await request('/api/embeddings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ texts }),
    signal,
  });
  return unwrap(response);
}

/**
 * @param {File} file
 * @returns {Promise<{ name: string, chars: number, dim: number, chunks: string[], vectors: string[], truncated: boolean }>}
 */
export async function uploadDocument(file) {
  const form = new FormData();
  form.append('file', file);
  return unwrap(await request('/api/documents', { method: 'POST', body: form }, 0));
}

/**
 * @typedef {Object} ChatHandlers
 * @property {(position: number) => void} onQueued
 * @property {() => void} onStart
 * @property {(text: string) => void} onReasoning
 * @property {(text: string) => void} onContent
 */

/**
 * Stream one answer. Resolves with the usage numbers once the server reports
 * that the answer is complete.
 * @param {object} body
 * @param {ChatHandlers} handlers
 * @param {AbortSignal} signal
 * @returns {Promise<Record<string, number>>}
 */
export async function streamChat(body, handlers, signal) {
  const response = await request('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok || !response.body) await unwrap(response);

  /** @type {Record<string, number> | null} */
  let usage = null;
  /** @type {string | null} */
  let failure = null;
  const parser = createSseParser((event, raw) => {
    const data = JSON.parse(raw);
    if (event === 'queued') handlers.onQueued(data.position);
    else if (event === 'start') handlers.onStart();
    else if (event === 'reasoning') handlers.onReasoning(data.text);
    else if (event === 'content') handlers.onContent(data.text);
    else if (event === 'done') usage = data.usage ?? {};
    else if (event === 'error') failure = data.message;
  });

  const reader = /** @type {ReadableStream<Uint8Array>} */ (response.body).getReader();
  const decoder = new TextDecoder();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.feed(decoder.decode(value, { stream: true }));
      if (failure !== null) throw new ApiError(failure);
    }
  } catch (error) {
    if (error instanceof ApiError || (error instanceof DOMException && error.name === 'AbortError')) throw error;
    throw new ApiError('Koneksi terputus sebelum jawaban selesai.');
  }
  if (failure !== null) throw new ApiError(failure);
  if (usage === null) throw new ApiError('Koneksi terputus sebelum jawaban selesai.');
  return usage;
}
