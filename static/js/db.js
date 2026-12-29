/** Browser storage for conversations and documents, backed by IndexedDB. */

const DB_NAME = 'rixxai';
const DB_VERSION = 1;
const STORES = ['conversations', 'documents'];

/**
 * @template T
 * @param {IDBRequest<T>} request
 * @returns {Promise<T>}
 */
function settle(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

/** @returns {Promise<IDBDatabase>} */
function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      for (const name of STORES) {
        if (!request.result.objectStoreNames.contains(name)) {
          request.result.createObjectStore(name, { keyPath: 'id' });
        }
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('IndexedDB terblokir'));
  });
}

/**
 * @typedef {Object} Storage
 * @property {boolean} persistent False when the browser refuses IndexedDB.
 * @property {(store: string) => Promise<any[]>} getAll
 * @property {(store: string, value: { id: string }) => Promise<void>} put
 * @property {(store: string, id: string) => Promise<void>} remove
 */

/** @returns {Storage} */
function memoryStorage() {
  /** @type {Record<string, Map<string, any>>} */
  const tables = Object.fromEntries(STORES.map((name) => [name, new Map()]));
  return {
    persistent: false,
    getAll: async (store) => [...tables[store].values()],
    put: async (store, value) => {
      tables[store].set(value.id, value);
    },
    remove: async (store, id) => {
      tables[store].delete(id);
    },
  };
}

/**
 * Open storage. Private windows of some browsers refuse IndexedDB, in which
 * case the data lives in memory until the tab closes.
 * @returns {Promise<Storage>}
 */
export async function openStorage() {
  let database;
  try {
    database = await openDatabase();
  } catch {
    return memoryStorage();
  }
  return {
    persistent: true,
    getAll: (store) => settle(database.transaction(store).objectStore(store).getAll()),
    put: async (store, value) => {
      await settle(database.transaction(store, 'readwrite').objectStore(store).put(value));
    },
    remove: async (store, id) => {
      await settle(database.transaction(store, 'readwrite').objectStore(store).delete(id));
    },
  };
}
