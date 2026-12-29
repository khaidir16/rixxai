/** The message thread: building messages, live updates while an answer streams, and scrolling. */

import { byId, copyText, h, icon } from '../dom.js';
import { highlighterReady, loadHighlighter, renderMarkdown, settlePartial } from '../markdown.js';
import * as store from '../store.js';

const STICK_PX = 120;
const RENDER_MS = 70;
const COPIED_MS = 1600;

/**
 * @typedef {Object} LiveView
 * @property {string} messageId
 * @property {'queued' | 'loading' | 'reasoning' | 'writing'} phase
 * @property {number} position
 * @property {string} content
 * @property {string} reasoning
 * @property {number} startedAt
 *
 * @typedef {Object} Parts
 * @property {HTMLElement} root
 * @property {HTMLElement} status
 * @property {HTMLElement} statusText
 * @property {HTMLElement} statusTime
 * @property {HTMLDetailsElement} reasoning
 * @property {HTMLElement} reasoningBody
 * @property {HTMLElement} prose
 * @property {HTMLElement} extras
 */

/** @param {{ onRegenerate: () => void }} hooks */
export function initMessages({ onRegenerate }) {
  const thread = byId('thread');
  const list = byId('messages');
  const jump = byId('jump');
  const announcer = byId('announcer');
  /** @type {Map<string, Parts>} */
  const parts = new Map();
  /** @type {store.Conversation | null} */
  let shown = null;
  /** @type {LiveView | null} */
  let live = null;
  let stick = true;
  let renderQueued = false;
  let lastRender = 0;
  let renderedContent = '';
  let renderCost = 0;
  let highlighterRequested = false;
  let clock = 0;

  const scrollToBottom = (smooth = false) => {
    thread.scrollTo({ top: thread.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  };

  /** @param {string | undefined} id */
  const modelLabel = (id) => store.findModel(id)?.label ?? id ?? 'AI';

  /** @param {string} content */
  const fillProse = (content) => renderMarkdown(content);

  /** @param {string} content */
  const wantHighlighter = (content) => {
    if (highlighterReady() || highlighterRequested || !content.includes('```')) return;
    highlighterRequested = true;
    void loadHighlighter().then(() => {
      highlighterRequested = false;
      if (!highlighterReady() || !shown) return;
      for (const message of shown.messages) {
        const item = parts.get(message.id);
        if (item && message.role === 'assistant' && message.content.includes('```') && live?.messageId !== message.id) {
          item.prose.replaceChildren(fillProse(message.content));
        }
      }
      renderedContent = '';
      scheduleRender();
    });
  };

  /** @param {store.Message} message */
  const userNode = (message) => h('li', { class: 'msg msg-user' }, h('div', { class: 'bubble' }, message.content));

  /** @param {store.Source[]} sources */
  const sourceNodes = (sources) => {
    const excerpt = h('blockquote', { class: 'source-excerpt', hidden: true });
    /** @type {HTMLElement[]} */
    const chips = sources.map((source, index) =>
      h(
        'button',
        {
          class: 'source',
          type: 'button',
          'aria-expanded': 'false',
          vars: { '--i': String(index) },
          onclick: (/** @type {Event} */ event) => {
            const chip = /** @type {HTMLElement} */ (event.currentTarget);
            const open = chip.getAttribute('aria-expanded') === 'true';
            for (const other of chips) other.setAttribute('aria-expanded', 'false');
            chip.setAttribute('aria-expanded', String(!open));
            excerpt.hidden = open;
            excerpt.textContent = source.text;
          },
        },
        h('b', {}, String(index + 1)),
        h('span', {}, source.name),
      ),
    );
    return [h('div', { class: 'sources', 'aria-label': 'Kutipan dokumen yang dipakai' }, chips), excerpt];
  };

  /**
   * @param {store.Message} message
   * @param {boolean} isLast
   */
  const actionNodes = (message, isLast) => {
    const copy = h(
      'button',
      {
        class: 'icon-btn swap',
        type: 'button',
        'aria-label': 'Salin jawaban',
        onclick: async () => {
          if (!(await copyText(message.content))) return;
          copy.classList.add('is-done');
          announcer.textContent = 'Jawaban disalin.';
          setTimeout(() => copy.classList.remove('is-done'), COPIED_MS);
        },
      },
      icon('copy'),
      icon('check'),
    );
    const speed = message.usage?.tokens_per_second;
    const meta =
      message.state === 'stopped' ? 'Dihentikan' : speed ? `${speed} token/dtk` : '';
    return h(
      'div',
      { class: 'msg-actions' },
      message.content ? copy : null,
      isLast
        ? h('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Jawab ulang', onclick: onRegenerate }, icon('retry'))
        : null,
      meta ? h('span', { class: 'msg-meta' }, meta) : null,
    );
  };

  /**
   * @param {Parts} item
   * @param {store.Message} message
   * @param {boolean} isLast
   */
  const paintFinal = (item, message, isLast) => {
    item.root.dataset.state = message.state ?? 'done';
    item.status.hidden = true;
    item.reasoning.hidden = !message.reasoning;
    item.reasoningBody.textContent = message.reasoning ?? '';
    item.prose.classList.remove('is-streaming');
    item.prose.hidden = !message.content;
    item.prose.replaceChildren(fillProse(message.content));
    wantHighlighter(message.content);
    /** @type {Node[]} */
    const extras = [];
    if (message.state === 'error') {
      extras.push(
        h(
          'div',
          { class: 'notice', role: 'alert' },
          icon('alert'),
          h('p', {}, message.error ?? 'Jawaban gagal dibuat.'),
          isLast ? h('button', { class: 'btn', type: 'button', onclick: onRegenerate }, 'Coba lagi') : null,
        ),
      );
    }
    if (message.sources?.length) extras.push(...sourceNodes(message.sources));
    if (message.state !== 'error') extras.push(actionNodes(message, isLast));
    item.extras.replaceChildren(...extras);
  };

  /**
   * @param {Parts} item
   * @param {LiveView} view
   */
  const paintLive = (item, view) => {
    const writing = view.phase === 'writing';
    item.root.dataset.state = writing ? 'streaming' : 'thinking';
    item.status.hidden = writing;
    if (view.phase === 'queued') {
      item.statusText.textContent =
        view.position > 0
          ? `Menunggu giliran, antrean ke-${view.position}`
          : 'Server AI sedang penuh, menunggu giliran';
    } else if (view.phase === 'loading') {
      item.statusText.textContent = `Menyiapkan ${modelLabel(item.root.dataset.model)}`;
    } else if (view.phase === 'reasoning') {
      item.statusText.textContent = 'Menalar';
    }
    const seconds = Math.floor((Date.now() - view.startedAt) / 1000);
    item.statusTime.textContent = seconds >= 3 ? `${seconds} dtk` : '';
    if (view.reasoning) {
      item.reasoning.hidden = false;
      item.reasoningBody.textContent = view.reasoning;
      if (item.reasoning.open) item.reasoningBody.scrollTop = item.reasoningBody.scrollHeight;
    }
    if (view.content !== renderedContent) {
      renderedContent = view.content;
      item.prose.hidden = !view.content;
      item.prose.classList.add('is-streaming');
      item.prose.replaceChildren(fillProse(settlePartial(view.content)));
      wantHighlighter(view.content);
    }
    item.extras.replaceChildren();
  };

  /**
   * @param {store.Message} message
   * @param {boolean} isLast
   */
  const assistantNode = (message, isLast) => {
    const statusText = h('span', { class: 'status-text' }, `Menyiapkan ${modelLabel(message.model)}`);
    const statusTime = h('span', { class: 'status-time' });
    const status = h(
      'div',
      { class: 'status', hidden: true },
      h('span', { class: 'blob', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')),
      statusText,
      statusTime,
    );
    const reasoningBody = h('div', { class: 'reasoning-body' });
    const reasoning = /** @type {HTMLDetailsElement} */ (
      h(
        'details',
        { class: 'reasoning', hidden: true },
        h('summary', {}, icon('brain'), h('span', {}, 'Penalaran'), icon('chevron', 'chevron')),
        reasoningBody,
      )
    );
    const prose = h('div', { class: 'prose', hidden: true });
    const extras = h('div', { class: 'msg-extras' });
    const root = h(
      'li',
      { class: 'msg msg-ai', 'data-model': message.model ?? '' },
      h(
        'div',
        { class: 'msg-head' },
        h('span', { class: 'orb', 'aria-hidden': 'true' }),
        h('span', { class: 'msg-model' }, modelLabel(message.model)),
      ),
      status,
      reasoning,
      prose,
      extras,
    );
    /** @type {Parts} */
    const item = { root, status, statusText, statusTime, reasoning, reasoningBody, prose, extras };
    parts.set(message.id, item);
    if (message.state === 'pending') {
      root.dataset.state = 'thinking';
      status.hidden = false;
    } else {
      paintFinal(item, message, isLast);
    }
    return root;
  };

  const renderLive = () => {
    renderQueued = false;
    const began = performance.now();
    lastRender = began;
    const item = live ? parts.get(live.messageId) : undefined;
    if (!live || !item) return;
    paintLive(item, live);
    if (stick) scrollToBottom();
    renderCost = performance.now() - began;
  };

  function scheduleRender() {
    if (renderQueued || !live) return;
    renderQueued = true;
    // A long answer takes longer to draw, so it is drawn less often and the page stays responsive.
    const interval = Math.max(RENDER_MS, renderCost * 3);
    const wait = Math.max(0, interval - (performance.now() - lastRender));
    setTimeout(() => requestAnimationFrame(renderLive), wait);
  }

  /**
   * Draw a conversation.
   * @param {store.Conversation | null} conversation
   * @param {'swap' | 'append' | 'plain'} mode `append` animates only the newest exchange.
   */
  const show = (conversation, mode = 'plain') => {
    shown = conversation;
    parts.clear();
    renderedContent = '';
    const messages = conversation?.messages ?? [];
    const nodes = messages.map((message, index) => {
      const isLast = index === messages.length - 1;
      const node = message.role === 'user' ? userNode(message) : assistantNode(message, isLast);
      node.style.setProperty('--i', String(Math.max(0, index - (messages.length - 9))));
      if (mode === 'append' && index >= messages.length - 2) node.classList.add('is-new');
      return node;
    });
    list.classList.toggle('is-swapping', mode === 'swap');
    list.replaceChildren(...nodes);
    stick = true;
    jump.classList.remove('is-on');
    scrollToBottom(mode === 'append');
  };

  /** @param {LiveView | null} view */
  const setLive = (view) => {
    live = view;
    clearInterval(clock);
    if (!view) return;
    clock = setInterval(scheduleRender, 1000);
    scheduleRender();
  };

  /** @param {LiveView} view */
  const updateLive = (view) => {
    live = view;
    scheduleRender();
  };

  /** @param {string} messageId */
  const settle = (messageId) => {
    if (live?.messageId === messageId) setLive(null);
    const item = parts.get(messageId);
    const conversation = shown ? store.conversationById(shown.id) : null;
    const message = conversation?.messages.find((candidate) => candidate.id === messageId);
    if (!item || !conversation || !message) return;
    shown = conversation;
    paintFinal(item, message, conversation.messages.at(-1)?.id === messageId);
    if (stick) scrollToBottom();
    announcer.textContent = message.state === 'error' ? 'Jawaban gagal dibuat.' : 'Jawaban selesai.';
  };

  thread.addEventListener(
    'scroll',
    () => {
      const gap = thread.scrollHeight - thread.scrollTop - thread.clientHeight;
      stick = gap < STICK_PX;
      jump.classList.toggle('is-on', !stick);
    },
    { passive: true },
  );
  jump.addEventListener('click', () => scrollToBottom(true));

  list.addEventListener('click', async (event) => {
    const button = /** @type {HTMLElement | null} */ (
      event.target instanceof Element ? event.target.closest('[data-copy-code]') : null
    );
    const code = button?.closest('figure')?.querySelector('pre');
    if (!button || !code) return;
    if (!(await copyText(code.textContent ?? ''))) return;
    button.textContent = 'Tersalin';
    button.classList.add('is-done');
    setTimeout(() => {
      button.textContent = 'Salin';
      button.classList.remove('is-done');
    }, COPIED_MS);
  });

  return { show, setLive, updateLive, settle, scrollToBottom };
}
