/** Documents for question answering: upload, the library sheet, and the chips above the composer. */

import { ApiError, uploadDocument } from '../api.js';
import { byId, h, icon } from '../dom.js';
import { formatBytes, newId } from '../format.js';
import { packVectors } from '../rag.js';
import * as store from '../store.js';
import { toast } from './toast.js';

export function initDocuments() {
  const chips = byId('doc-chips');
  const count = byId('docs-count');
  /** @type {{ id: string, name: string }[]} */
  let pending = [];
  /** @type {HTMLDialogElement | null} */
  let sheet = null;
  /** @type {HTMLElement | null} */
  let sheetList = null;
  let dragDepth = 0;

  const limits = () => store.config().limits;

  /** @param {string} name */
  const extensionOf = (name) => {
    const dot = name.lastIndexOf('.');
    return dot < 0 ? '' : name.slice(dot).toLowerCase();
  };

  const renderChips = () => {
    const attached = new Set(store.selection().docIds);
    const nodes = [
      ...pending.map((item) =>
        h('li', { class: 'chip is-busy', title: `Membaca ${item.name}` }, icon('file'), h('span', { class: 'chip-name' }, item.name)),
      ),
      ...store
        .documents()
        .filter((document) => attached.has(document.id))
        .map((document) =>
          h(
            'li',
            { class: 'chip', title: document.name },
            icon('file'),
            h('span', { class: 'chip-name' }, document.name),
            h(
              'button',
              {
                class: 'icon-btn',
                type: 'button',
                'aria-label': `Lepas ${document.name} dari percakapan ini`,
                onclick: () => store.setDocumentAttached(document.id, false),
              },
              icon('close'),
            ),
          ),
        ),
    ];
    chips.replaceChildren(...nodes);
    const total = store.documents().length;
    count.hidden = total === 0;
    count.textContent = String(total);
  };

  const renderSheet = () => {
    if (!sheetList) return;
    const focused = /** @type {HTMLElement | null} */ (
      sheetList.contains(document.activeElement) ? document.activeElement : null
    );
    const focusKey = focused?.dataset.focusKey;
    const attached = new Set(store.selection().docIds);
    const all = store.documents();
    if (all.length === 0) {
      sheetList.replaceChildren(
        h('p', { class: 'sheet-empty' }, 'Belum ada dokumen. Unggah berkas, lalu tanyakan isinya di percakapan.'),
      );
      if (focusKey) /** @type {HTMLElement | null} */ (sheet?.querySelector('.upload-zone'))?.focus();
      return;
    }
    sheetList.replaceChildren(
      ...all.map((document, index) =>
        h(
          'li',
          { class: 'doc-row', vars: { '--i': String(Math.min(index, 8)) } },
          icon('file'),
          h(
            'div',
            { class: 'doc-info' },
            h('span', { class: 'doc-name', title: document.name }, document.name),
            h(
              'span',
              { class: 'doc-meta' },
              `${document.chunks.length} bagian · ${formatBytes(document.size)}${document.truncated ? ' · terpotong' : ''}`,
            ),
          ),
          h('button', {
            class: 'switch',
            type: 'button',
            role: 'switch',
            'data-focus-key': `switch:${document.id}`,
            'aria-checked': String(attached.has(document.id)),
            'aria-label': `Pakai ${document.name} di percakapan ini`,
            onclick: () => store.setDocumentAttached(document.id, !attached.has(document.id)),
          }),
          h(
            'button',
            {
              class: 'icon-btn',
              type: 'button',
              'data-focus-key': `delete:${document.id}`,
              'aria-label': `Hapus ${document.name}`,
              onclick: () => void store.removeDocument(document.id),
            },
            icon('trash'),
          ),
        ),
      ),
    );
    if (focusKey) {
      const same = sheetList.querySelector(`[data-focus-key="${CSS.escape(focusKey)}"]`);
      /** @type {HTMLElement | null} */ (same ?? sheet?.querySelector('.upload-zone'))?.focus();
    }
  };

  const buildSheet = () => {
    const megabytes = Math.round(limits().max_upload_bytes / (1024 * 1024));
    const kinds = limits()
      .upload_extensions.map((/** @type {string} */ extension) => extension.slice(1).toUpperCase())
      .join(', ');
    sheetList = h('ul', { class: 'doc-list' });
    const dialog = /** @type {HTMLDialogElement} */ (
      h(
        'dialog',
        { class: 'sheet glass glass-thick', 'aria-labelledby': 'docs-title' },
        h(
          'header',
          { class: 'sheet-head' },
          h('h2', { id: 'docs-title' }, 'Dokumen'),
          h(
            'button',
            { class: 'icon-btn', type: 'button', 'aria-label': 'Tutup', onclick: () => dialog.close() },
            icon('close'),
          ),
        ),
        h(
          'p',
          { class: 'sheet-lede' },
          'Server membaca berkas sekali, lalu teks dan indeksnya disimpan di browser ini saja.',
        ),
        h(
          'button',
          { class: 'upload-zone', type: 'button', onclick: () => byId('file-input').click() },
          icon('upload'),
          'Unggah dokumen',
          h('small', {}, `${kinds}, paling besar ${megabytes} MB`),
        ),
        sheetList,
      )
    );
    // A click on the dimmed area outside the panel closes the sheet.
    dialog.addEventListener('click', (event) => {
      // Clicks from the keyboard report position 0,0, so only clicks on the dialog itself count.
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      const inside =
        event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
      if (!inside) dialog.close();
    });
    byId('overlays').append(dialog);
    return dialog;
  };

  const openSheet = () => {
    sheet ??= buildSheet();
    renderSheet();
    if (!sheet.open) sheet.showModal();
  };

  /** @param {File} file */
  const uploadOne = async (file) => {
    if (!limits().upload_extensions.includes(extensionOf(file.name))) {
      toast(`${file.name} tidak didukung. Pakai berkas ${limits().upload_extensions.join(', ')}.`, { tone: 'error' });
      return;
    }
    if (file.size > limits().max_upload_bytes) {
      const megabytes = Math.round(limits().max_upload_bytes / (1024 * 1024));
      toast(`${file.name} melebihi batas ${megabytes} MB.`, { tone: 'error' });
      return;
    }
    const ticket = { id: newId(), name: file.name };
    const conversationId = store.activeConversation()?.id ?? null;
    pending = [...pending, ticket];
    renderChips();
    try {
      const result = await uploadDocument(file);
      await store.addDocument(
        {
          name: result.name,
          size: file.size,
          dim: result.dim,
          chunks: result.chunks,
          vectors: packVectors(result.vectors, result.dim),
          truncated: result.truncated,
        },
        conversationId,
      );
      toast(
        result.truncated
          ? `${result.name} terlalu panjang, jadi hanya ${result.chunks.length} bagian pertama yang dipakai.`
          : `${result.name} siap ditanyakan.`,
      );
    } catch (error) {
      const reason = error instanceof ApiError ? error.message : 'Berkas tidak bisa disimpan di browser ini.';
      toast(`${file.name}: ${reason}`, { tone: 'error', duration: 7000 });
    } finally {
      pending = pending.filter((item) => item.id !== ticket.id);
      renderChips();
    }
  };

  /** @param {File[]} files */
  const upload = (files) => {
    for (const file of files.slice(0, 4)) void uploadOne(file);
  };

  /** @param {DragEvent} event */
  const carriesFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes('Files');

  addEventListener('dragenter', (event) => {
    if (!carriesFiles(event)) return;
    dragDepth += 1;
    document.body.classList.add('is-dragging');
  });
  addEventListener('dragleave', (event) => {
    if (!carriesFiles(event)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) document.body.classList.remove('is-dragging');
  });
  addEventListener('dragover', (event) => {
    if (carriesFiles(event)) event.preventDefault();
  });
  addEventListener('drop', (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    dragDepth = 0;
    document.body.classList.remove('is-dragging');
    upload([...(event.dataTransfer?.files ?? [])]);
  });

  byId('open-docs').addEventListener('click', openSheet);
  store.on('documents', () => {
    renderChips();
    renderSheet();
  });
  store.on('selection', () => {
    renderChips();
    renderSheet();
  });
  renderChips();

  return { upload, hasPending: () => pending.length > 0 };
}
