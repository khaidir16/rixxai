/** Markdown to sanitized DOM, with code highlighting loaded on first use. */

import { Marked } from '/vendor/marked.esm.js';
import DOMPurify from '/vendor/purify.es.mjs';

/** @type {any} */
let highlighter = null;
/** @type {Promise<void> | null} */
let highlighterLoading = null;

const ALLOWED_TAGS = [
  'a', 'blockquote', 'br', 'button', 'code', 'del', 'em', 'figcaption', 'figure', 'h1', 'h2', 'h3', 'h4',
  'h5', 'h6', 'hr', 'li', 'ol', 'p', 'pre', 's', 'span', 'strong', 'sub', 'sup', 'table', 'tbody', 'td',
  'th', 'thead', 'tr', 'ul',
];
const ALLOWED_ATTR = ['href', 'title', 'class', 'type', 'start', 'align', 'colspan', 'rowspan', 'data-copy-code'];
const SAFE_LINK = /^(https?:|mailto:)/i;

/** @param {string} text */
function escapeHtml(text) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const marked = new Marked({ gfm: true, breaks: true });

marked.use({
  renderer: {
    /** @param {{ text: string, lang?: string }} token */
    code({ text, lang }) {
      const language = (lang ?? '').trim().split(/\s+/)[0].toLowerCase();
      const known = Boolean(highlighter && language && highlighter.getLanguage(language));
      const body = known
        ? highlighter.highlight(text, { language, ignoreIllegals: true }).value
        : escapeHtml(text);
      return (
        `<figure class="code"><figcaption><span>${escapeHtml(language || 'teks')}</span>` +
        '<button type="button" class="code-copy" data-copy-code="1">Salin</button></figcaption>' +
        `<pre><code class="hljs">${body}</code></pre></figure>`
      );
    },
    // Raw HTML in an answer is shown as text instead of being interpreted.
    /** @param {{ text: string }} token */
    html({ text }) {
      return escapeHtml(text);
    },
  },
});

DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.nodeName !== 'A') return;
  const href = node.getAttribute('href') ?? '';
  if (!SAFE_LINK.test(href)) {
    node.removeAttribute('href');
    return;
  }
  node.setAttribute('target', '_blank');
  node.setAttribute('rel', 'noopener noreferrer nofollow');
});

/**
 * Load the highlighter once. Code blocks render plain until it arrives.
 * @returns {Promise<void>}
 */
export function loadHighlighter() {
  if (!highlighterLoading) {
    highlighterLoading = import('/vendor/highlight.min.js')
      .then((module) => {
        highlighter = module.default;
      })
      .catch(() => {
        highlighterLoading = null;
      });
  }
  return highlighterLoading;
}

/** @returns {boolean} */
export function highlighterReady() {
  return highlighter !== null;
}

/**
 * Close bold markers that a half-streamed answer has opened, so that the
 * text does not flash raw asterisks while it arrives.
 * @param {string} text
 * @returns {string}
 */
export function settlePartial(text) {
  const insideFence = (text.match(/^```/gm) ?? []).length % 2 === 1;
  if (insideFence) return text;
  const lastLine = text.slice(text.lastIndexOf('\n') + 1);
  const boldMarkers = (lastLine.match(/\*\*/g) ?? []).length;
  if (boldMarkers % 2 === 1) return lastLine.endsWith('**') ? text.slice(0, -2) : `${text}**`;
  // A lone trailing asterisk is the first half of a marker that has not arrived yet.
  return /(^|[^*])\*$/.test(lastLine) ? text.slice(0, -1) : text;
}

/**
 * @param {string} text Markdown source
 * @returns {DocumentFragment} sanitized nodes
 */
export function renderMarkdown(text) {
  const html = /** @type {string} */ (marked.parse(text));
  const fragment = DOMPurify.sanitize(html, {
    ALLOWED_TAGS,
    ALLOWED_ATTR,
    ALLOW_DATA_ATTR: false,
    RETURN_DOM_FRAGMENT: true,
  });
  for (const table of fragment.querySelectorAll('table')) {
    const wrapper = document.createElement('div');
    wrapper.className = 'table-wrap';
    table.replaceWith(wrapper);
    wrapper.append(table);
  }
  return fragment;
}
