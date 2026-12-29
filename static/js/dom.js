/** Small DOM helpers. Every element is built through the DOM API, never from HTML strings. */

const SVG_NS = 'http://www.w3.org/2000/svg';

/**
 * @template {HTMLElement} T
 * @param {string} id
 * @returns {T}
 */
export function byId(id) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Elemen #${id} tidak ada di halaman`);
  return /** @type {T} */ (element);
}

/**
 * Create an element.
 * Keys that start with "on" add listeners, `class` sets the class name,
 * `vars` sets CSS custom properties, known DOM properties are assigned, and
 * every other key becomes an attribute.
 * @param {string} tag
 * @param {Record<string, unknown>} [props]
 * @param {...(Node | string | null | undefined | false | Array<Node | string | null | undefined | false>)} children
 * @returns {HTMLElement}
 */
export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class') {
      element.className = String(value);
    } else if (key === 'vars') {
      for (const [name, text] of Object.entries(/** @type {Record<string, string>} */ (value))) {
        element.style.setProperty(name, String(text));
      }
    } else if (key.startsWith('on') && typeof value === 'function') {
      element.addEventListener(key.slice(2).toLowerCase(), /** @type {EventListener} */ (value));
    } else if (key in element && !key.startsWith('aria') && key !== 'role') {
      /** @type {Record<string, unknown>} */ (/** @type {unknown} */ (element))[key] = value;
    } else {
      element.setAttribute(key, value === true ? '' : String(value));
    }
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) element.append(child);
  }
  return element;
}

/**
 * @param {string} name Icon id without the "i-" prefix.
 * @param {string} [className]
 * @returns {SVGSVGElement}
 */
export function icon(name, className = '') {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', className ? `icon ${className}` : 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(SVG_NS, 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  return svg;
}

/** @returns {boolean} */
export function prefersReducedMotion() {
  return matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/** @returns {boolean} */
export function isNarrow() {
  return matchMedia('(max-width: 860px)').matches;
}

/**
 * Run a DOM change inside a view transition where the browser supports it.
 * @param {() => void} change
 * @returns {Promise<void>}
 */
export function withViewTransition(change) {
  if (!document.startViewTransition || prefersReducedMotion()) {
    change();
    return Promise.resolve();
  }
  return document.startViewTransition(change).finished.catch(() => undefined);
}

/**
 * @param {string} text
 * @returns {Promise<boolean>}
 */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
