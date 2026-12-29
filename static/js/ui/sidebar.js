/** Conversation history: list, search, rename, delete, and the panel itself. */

import { byId, h, icon, isNarrow } from '../dom.js';
import { periodLabel } from '../format.js';
import * as store from '../store.js';
import { toast } from './toast.js';

/** @param {{ onNewChat: () => void, onBeforeDelete: (conversationId: string) => void }} hooks */
export function initSidebar({ onNewChat, onBeforeDelete }) {
  const app = byId('app');
  const stage = byId('stage');
  const closeButton = byId('sidebar-close');
  const sidebar = byId('sidebar');
  const list = byId('history');
  const search = /** @type {HTMLInputElement} */ (byId('history-search'));
  const openButton = byId('sidebar-open');
  const indicator = h('div', { class: 'history-indicator', 'aria-hidden': 'true' });
  /** @type {string | null} */
  let renamingId = null;
  /** @type {string | null} */
  let freshId = null;

  /**
   * @param {boolean} open
   * @param {{ moveFocus?: boolean }} [options] Move focus to the control that undoes the change.
   */
  const setOpen = (open, { moveFocus = false } = {}) => {
    const focusInside = sidebar.contains(document.activeElement);
    app.dataset.sidebar = open ? 'open' : 'closed';
    openButton.setAttribute('aria-expanded', String(open));
    sidebar.inert = !open;
    // On a phone the open drawer covers the stage, so the stage leaves the tab order.
    stage.inert = open && isNarrow();
    if (!isNarrow()) store.writePrefs({ sidebar: open });
    if (open && moveFocus) closeButton.focus();
    else if (!open && (moveFocus || focusInside)) openButton.focus();
  };

  const placeIndicator = () => {
    const active = /** @type {HTMLElement | null} */ (list.querySelector('.history-item.is-active'));
    indicator.classList.toggle('is-on', active !== null);
    if (active) indicator.style.transform = `translateY(${active.offsetTop}px)`;
  };

  /** @param {store.Conversation} conversation */
  const remove = async (conversation) => {
    onBeforeDelete(conversation.id);
    const removed = await store.deleteConversation(conversation.id);
    if (!removed) return;
    toast('Percakapan dihapus.', {
      action: { label: 'Urungkan', run: () => store.restoreConversation(removed) },
    });
  };

  /** @param {store.Conversation} conversation */
  const renameField = (conversation) => {
    const input = /** @type {HTMLInputElement} */ (
      h('input', {
        class: 'history-rename',
        type: 'text',
        value: conversation.title,
        maxLength: 80,
        'aria-label': 'Nama percakapan',
      })
    );
    let finished = false;
    /** @param {boolean} save */
    const finish = (save) => {
      if (finished) return;
      finished = true;
      renamingId = null;
      if (save) store.renameConversation(conversation.id, input.value);
      render();
    };
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') finish(true);
      else if (event.key === 'Escape') finish(false);
    });
    input.addEventListener('blur', () => finish(true));
    queueMicrotask(() => {
      input.focus();
      input.select();
    });
    return input;
  };

  /**
   * @param {store.Conversation} conversation
   * @param {boolean} active
   */
  const row = (conversation, active) => {
    const classes = ['history-item'];
    if (active) classes.push('is-active');
    if (conversation.id === freshId) classes.push('is-new');
    if (conversation.id === renamingId) {
      return h('div', { class: classes.join(' ') }, renameField(conversation));
    }
    return h(
      'div',
      { class: classes.join(' ') },
      h(
        'button',
        {
          class: 'history-open',
          type: 'button',
          title: conversation.title,
          'aria-current': active ? 'true' : null,
          onclick: () => {
            store.selectConversation(conversation.id);
            if (isNarrow()) setOpen(false);
          },
        },
        conversation.title,
      ),
      h(
        'div',
        { class: 'history-actions' },
        h(
          'button',
          {
            class: 'icon-btn',
            type: 'button',
            'aria-label': `Ganti nama: ${conversation.title}`,
            onclick: () => {
              renamingId = conversation.id;
              render();
            },
          },
          icon('pencil'),
        ),
        h(
          'button',
          {
            class: 'icon-btn',
            type: 'button',
            'aria-label': `Hapus: ${conversation.title}`,
            onclick: () => void remove(conversation),
          },
          icon('trash'),
        ),
      ),
    );
  };

  function render() {
    const query = search.value.trim().toLowerCase();
    const activeId = store.activeConversation()?.id ?? null;
    const all = store.conversations();
    const shown = query
      ? all.filter(
          (conversation) =>
            conversation.title.toLowerCase().includes(query) ||
            conversation.messages.some((message) => message.content.toLowerCase().includes(query)),
        )
      : all;
    /** @type {Node[]} */
    const nodes = [indicator];
    if (shown.length === 0) {
      const text = query
        ? `Tidak ada percakapan yang memuat "${search.value.trim()}".`
        : 'Belum ada percakapan. Riwayat tersimpan di browser ini.';
      nodes.push(h('p', { class: 'history-empty' }, text));
    }
    let period = '';
    for (const conversation of shown) {
      const label = periodLabel(conversation.updatedAt);
      if (label !== period) {
        period = label;
        nodes.push(h('p', { class: 'history-group' }, label));
      }
      nodes.push(row(conversation, conversation.id === activeId));
    }
    list.replaceChildren(...nodes);
    freshId = null;
    placeIndicator();
  }

  openButton.addEventListener('click', () => setOpen(true, { moveFocus: true }));
  closeButton.addEventListener('click', () => setOpen(false, { moveFocus: true }));
  byId('scrim').addEventListener('click', () => setOpen(false));
  for (const id of ['new-chat', 'new-chat-top']) {
    byId(id).addEventListener('click', () => {
      if (isNarrow()) setOpen(false);
      onNewChat();
    });
  }
  search.addEventListener('input', render);
  document.addEventListener('keydown', (event) => {
    // An open dialog handles its own Escape.
    if (event.key !== 'Escape' || document.querySelector('dialog[open]')) return;
    if (isNarrow() && app.dataset.sidebar === 'open') setOpen(false, { moveFocus: true });
  });
  matchMedia('(max-width: 860px)').addEventListener('change', (event) => {
    setOpen(event.matches ? false : store.prefs().sidebar !== false);
  });

  store.on('conversations', (/** @type {{ added?: string } | undefined} */ change) => {
    freshId = change?.added ?? null;
    render();
  });
  store.on('active', render);

  setOpen(isNarrow() ? false : store.prefs().sidebar !== false);
  render();
}
