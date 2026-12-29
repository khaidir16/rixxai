/** A listbox that unfolds from the control that opened it. */

import { h, icon } from '../dom.js';

const CLOSE_MS = 200;
const GAP_PX = 8;

/** @type {(() => void) | null} */
let closeCurrent = null;

/**
 * @typedef {{ id: string, name: string, blurb: string, tag?: string, icon?: string }} Option
 */

/**
 * @param {Object} config
 * @param {HTMLElement} config.anchor
 * @param {string} config.title
 * @param {Option[]} config.options
 * @param {string} config.selectedId
 * @param {(id: string) => void} config.onSelect
 */
export function openListbox({ anchor, title, options, selectedId, onSelect }) {
  if (anchor.getAttribute('aria-expanded') === 'true') {
    closeCurrent?.();
    return;
  }
  closeCurrent?.();

  const buttons = options.map((option, index) =>
    h(
      'button',
      {
        class: 'option',
        type: 'button',
        role: 'option',
        'aria-selected': String(option.id === selectedId),
        vars: { '--i': String(index) },
        onclick: () => {
          close();
          onSelect(option.id);
        },
      },
      option.icon ? h('span', { class: 'option-icon' }, icon(option.icon)) : h('span', {}),
      h(
        'span',
        { class: 'option-text' },
        h('span', { class: 'option-name' }, option.name, option.tag ? h('span', { class: 'tag' }, option.tag) : null),
        h('span', { class: 'option-blurb' }, option.blurb),
      ),
      icon('check', 'option-check'),
    ),
  );
  const panel = h(
    'div',
    { class: 'popover glass glass-thick', role: 'listbox', 'aria-label': title, tabIndex: -1 },
    h('p', { class: 'popover-title', 'aria-hidden': 'true' }, title),
    h('div', { class: 'options' }, buttons),
  );
  document.getElementById('overlays')?.append(panel);

  const place = () => {
    const box = anchor.getBoundingClientRect();
    const width = panel.offsetWidth;
    const left = Math.max(GAP_PX, Math.min(box.left, innerWidth - width - GAP_PX));
    panel.style.left = `${left}px`;
    panel.style.top = `${box.bottom + GAP_PX}px`;
    panel.style.setProperty('--origin-x', `${box.left + box.width / 2 - left}px`);
  };

  /** @param {number} step */
  const move = (step) => {
    const index = buttons.indexOf(/** @type {HTMLElement} */ (document.activeElement));
    const next = (index + step + buttons.length) % buttons.length;
    buttons[next].focus();
  };

  /** @param {KeyboardEvent} event */
  const onKey = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      close();
      anchor.focus();
    } else if (event.key === 'ArrowDown') {
      event.preventDefault();
      move(1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      move(-1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      buttons[0].focus();
    } else if (event.key === 'End') {
      event.preventDefault();
      buttons[buttons.length - 1].focus();
    } else if (event.key === 'Tab') {
      // Focus returns to the control first, so the browser then moves on from there.
      close();
      anchor.focus();
    }
  };

  /** @param {PointerEvent} event */
  const onOutside = (event) => {
    const target = /** @type {Node} */ (event.target);
    if (!panel.contains(target) && !anchor.contains(target)) close();
  };

  function close() {
    if (closeCurrent !== close) return;
    closeCurrent = null;
    anchor.setAttribute('aria-expanded', 'false');
    panel.classList.remove('is-open');
    panel.removeEventListener('keydown', onKey);
    document.removeEventListener('pointerdown', onOutside, true);
    removeEventListener('resize', close);
    setTimeout(() => panel.remove(), CLOSE_MS);
  }

  closeCurrent = close;
  anchor.setAttribute('aria-expanded', 'true');
  place();
  panel.addEventListener('keydown', onKey);
  document.addEventListener('pointerdown', onOutside, true);
  addEventListener('resize', close);
  requestAnimationFrame(() => {
    panel.classList.add('is-open');
    const selected = buttons.find((button) => button.getAttribute('aria-selected') === 'true');
    (selected ?? buttons[0])?.focus({ preventScroll: true });
    selected?.scrollIntoView({ block: 'nearest' });
  });
}

export function closeListbox() {
  closeCurrent?.();
}
