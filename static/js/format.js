/** Text formatting for dates, sizes, and labels. */

const DAY_MS = 86_400_000;

/**
 * @param {Date} [now]
 * @returns {string}
 */
export function greeting(now = new Date()) {
  const hour = now.getHours();
  if (hour < 4) return 'Selamat malam.';
  if (hour < 11) return 'Selamat pagi.';
  if (hour < 15) return 'Selamat siang.';
  if (hour < 18) return 'Selamat sore.';
  return 'Selamat malam.';
}

/**
 * Name the period that a timestamp falls in, relative to today.
 * @param {number} timestamp
 * @param {Date} [now]
 * @returns {string}
 */
export function periodLabel(timestamp, now = new Date()) {
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (timestamp >= startOfToday) return 'Hari ini';
  if (timestamp >= startOfToday - DAY_MS) return 'Kemarin';
  if (timestamp >= startOfToday - 7 * DAY_MS) return '7 hari terakhir';
  return 'Lebih lama';
}

/**
 * @param {number} bytes
 * @returns {string}
 */
export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} MB`;
}

/**
 * Shorten the first message of a conversation into its title.
 * @param {string} text
 * @returns {string}
 */
export function titleFrom(text) {
  const line = text.trim().split('\n')[0].replace(/\s+/g, ' ');
  return line.length > 52 ? `${line.slice(0, 50).trimEnd()}…` : line || 'Percakapan baru';
}

/** @returns {string} */
export function newId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}
