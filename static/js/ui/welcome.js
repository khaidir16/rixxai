/** Empty state: greeting, persona tiles, and starter questions. */

import { byId, h, icon } from '../dom.js';
import { greeting } from '../format.js';
import * as store from '../store.js';

/** @param {{ onSuggestion: (text: string) => void }} hooks */
export function initWelcome({ onSuggestion }) {
  const root = byId('welcome');
  /** @type {HTMLElement[]} */
  let tiles = [];
  const suggestions = h('ul', { class: 'suggestions', 'aria-label': 'Contoh pertanyaan' });

  /**
   * @param {string} text
   * @param {number} offset
   */
  const words = (text, offset) =>
    text.split(' ').flatMap((word, index) => [
      h('span', { class: 'w', vars: { '--i': String(offset + index) } }, word),
      ' ',
    ]);

  const refresh = () => {
    const { persona } = store.selection();
    for (const tile of tiles) tile.setAttribute('aria-checked', String(tile.dataset.id === persona.id));
    suggestions.replaceChildren(
      ...persona.suggestions.map((/** @type {string} */ text, /** @type {number} */ index) =>
        h(
          'li',
          { vars: { '--i': String(index) } },
          h(
            'button',
            { class: 'suggestion', type: 'button', onclick: () => onSuggestion(text) },
            h('span', {}, text),
            icon('send'),
          ),
        ),
      ),
    );
  };

  /** Stretch one gradient across the words of the second greeting line. */
  const spreadGradient = () => {
    const line = /** @type {HTMLElement | null} */ (root.querySelector('.greeting-sub'));
    if (!line) return;
    const colored = /** @type {HTMLElement[]} */ ([...line.querySelectorAll('.w')]);
    const right = Math.max(...colored.map((word) => word.offsetLeft + word.offsetWidth));
    const left = Math.min(...colored.map((word) => word.offsetLeft));
    for (const word of colored) {
      word.style.setProperty('--line-w', `${Math.max(right - left, 1)}px`);
      word.style.setProperty('--word-x', `${word.offsetLeft - left}px`);
    }
  };

  /** @param {{ quick?: boolean }} [options] */
  const show = ({ quick = false } = {}) => {
    const hello = greeting();
    const helloWords = words(hello, 0);
    const question = words('Mau bahas apa hari ini?', hello.split(' ').length);
    tiles = store.config().personas.map((/** @type {any} */ persona, /** @type {number} */ index) =>
      h(
        'button',
        {
          class: 'persona-tile glass',
          type: 'button',
          role: 'radio',
          'data-id': persona.id,
          'data-glare': '',
          'data-tilt': '',
          vars: { '--i': String(index) },
          onclick: () => store.setPersona(persona.id),
        },
        h('span', { class: 'tile-icon' }, icon(persona.id)),
        h('span', { class: 'tile-model' }, store.findModel(persona.model)?.label ?? ''),
        h('span', { class: 'tile-name' }, persona.name),
        h('span', { class: 'tile-blurb' }, persona.blurb),
      ),
    );
    root.className = quick ? 'welcome is-quick' : 'welcome';
    root.replaceChildren(
      h('h1', { class: 'greeting' }, helloWords, h('br'), h('span', { class: 'greeting-sub' }, question)),
      h('div', { class: 'persona-grid', role: 'radiogroup', 'aria-label': 'Pilih persona' }, tiles),
      suggestions,
    );
    root.hidden = false;
    refresh();
    spreadGradient();
  };

  const hide = () => {
    root.hidden = true;
    root.replaceChildren();
    tiles = [];
  };

  store.on('selection', () => {
    if (!root.hidden) refresh();
  });
  addEventListener('resize', () => {
    if (!root.hidden) spreadGradient();
  });
  document.fonts?.ready.then(() => {
    if (!root.hidden) spreadGradient();
  });

  return { show, hide };
}
