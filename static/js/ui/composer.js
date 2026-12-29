/** The message field, with send and stop on one button. */

import { byId } from '../dom.js';
import * as store from '../store.js';

/** @param {{ onSend: (text: string) => void, onStop: () => void, onAttach: (files: File[]) => void }} hooks */
export function initComposer({ onSend, onStop, onAttach }) {
  const form = /** @type {HTMLFormElement} */ (byId('composer'));
  const input = /** @type {HTMLTextAreaElement} */ (byId('composer-input'));
  const send = /** @type {HTMLButtonElement} */ (byId('send'));
  const fileInput = /** @type {HTMLInputElement} */ (byId('file-input'));
  const dock = byId('dock');
  const growsByItself = CSS.supports('field-sizing', 'content');
  const touch = matchMedia('(pointer: coarse)');
  let busy = false;

  input.maxLength = store.config().limits.max_message_chars;
  fileInput.accept = store.config().limits.upload_extensions.join(',');

  const fit = () => {
    if (growsByItself) return;
    input.style.height = 'auto';
    input.style.height = `${input.scrollHeight}px`;
  };

  const refresh = () => {
    send.disabled = !busy && input.value.trim() === '';
    send.setAttribute('aria-label', busy ? 'Hentikan jawaban' : 'Kirim pesan');
    form.classList.toggle('is-busy', busy);
  };

  const submit = () => {
    if (busy) {
      onStop();
      return;
    }
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    fit();
    refresh();
    onSend(text);
  };

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    submit();
  });
  input.addEventListener('input', () => {
    fit();
    refresh();
  });
  input.addEventListener('keydown', (event) => {
    // On touch keyboards Enter adds a line, since those keyboards have no Shift+Enter.
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing || touch.matches) return;
    event.preventDefault();
    if (!busy) submit();
  });
  byId('attach').addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => {
    onAttach([...(fileInput.files ?? [])]);
    fileInput.value = '';
  });

  // The thread and the toasts keep clear of the dock, whose height follows the text.
  new ResizeObserver(() => {
    document.documentElement.style.setProperty('--dock-h', `${dock.offsetHeight}px`);
  }).observe(dock);

  refresh();

  return {
    /** @param {boolean} next */
    setBusy(next) {
      busy = next;
      refresh();
    },
    /** @param {string} text */
    fill(text) {
      input.value = text;
      fit();
      refresh();
    },
    focus() {
      if (!touch.matches) input.focus({ preventScroll: true });
    },
  };
}
