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

/**
 * Run one write and wait for its transaction to commit. A full disk is
 * reported at commit time, after the request itself has succeeded.
 * @param {IDBDatabase} database
 * @param {string} store
 * @param {(objectStore: IDBObjectStore) => void} write
 * @returns {Promise<void>}
 */
function commit(database, store, write) {
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(store, 'readwrite');
    transaction.oncomplete = () => resolve();
    transaction.onabort = () => reject(transaction.error ?? new Error('Transaksi dibatalkan'));
    transaction.onerror = () => reject(transaction.error);
    write(transaction.objectStore(store));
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
    put: (store, value) => commit(database, store, (objectStore) => objectStore.put(value)),
    remove: (store, id) => commit(database, store, (objectStore) => objectStore.delete(id)),
  };
}
