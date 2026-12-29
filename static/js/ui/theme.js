/** Light and dark theme, switched with a ripple that starts at the toggle. */

import { byId, prefersReducedMotion } from '../dom.js';

const STORAGE_KEY = 'rixxai.theme';
const THEME_COLORS = { dark: '#06141d', light: '#eaf3f5' };

/** @param {'dark' | 'light'} theme */
function apply(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', THEME_COLORS[theme]);
}

/** @param {() => void} onChange Called after the theme has changed. */
export function initTheme(onChange) {
  const button = byId('theme-toggle');
  const current = () => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark');
  apply(current());

  button.addEventListener('click', () => {
    const next = current() === 'dark' ? 'light' : 'dark';
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Without storage the choice lasts for this visit only.
    }
    const change = () => {
      apply(next);
      onChange();
    };
    if (!document.startViewTransition || prefersReducedMotion()) {
      change();
      return;
    }
    const box = button.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    const root = document.documentElement;
    root.style.setProperty('--vt-x', `${x}px`);
    root.style.setProperty('--vt-y', `${y}px`);
    root.style.setProperty('--vt-r', `${radius}px`);
    root.classList.add('is-theme-switch');
    document
      .startViewTransition(change)
      .finished.catch(() => undefined)
      .then(() => root.classList.remove('is-theme-switch'));
  });
}
