/** Short messages that rise above the composer. */

import { byId, h, icon } from '../dom.js';

const LEAVE_MS = 200;

/**
 * @param {string} message
 * @param {{ tone?: 'info' | 'error', duration?: number, action?: { label: string, run: () => void } }} [options]
 */
export function toast(message, { tone = 'info', duration = 4200, action } = {}) {
  const container = byId('toasts');
  let timer = 0;
  const dismiss = () => {
    clearTimeout(timer);
    if (node.classList.contains('is-leaving')) return;
    node.classList.add('is-leaving');
    setTimeout(() => node.remove(), LEAVE_MS);
  };
  const node = h(
    'div',
    { class: tone === 'error' ? 'toast glass glass-thick is-error' : 'toast glass glass-thick' },
    tone === 'error' ? icon('alert') : null,
    h('p', {}, message),
    action
      ? h(
          'button',
          {
            class: 'btn',
            type: 'button',
            onclick: () => {
              action.run();
              dismiss();
            },
          },
          action.label,
        )
      : null,
  );
  container.append(node);
  while (container.children.length > 3) container.firstElementChild?.remove();
  timer = setTimeout(dismiss, action ? Math.max(duration, 6000) : duration);
}
