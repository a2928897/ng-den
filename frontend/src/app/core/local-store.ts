import { Service } from '@angular/core';

const STORE = 'content';

/**
 * Device cache, kept separate for each member. JSON lives in IndexedDB and
 * image files in Cache Storage. Every failure is treated as a cache miss, so
 * the reader still works when the browser blocks or evicts storage.
 */
@Service()
export class LocalStore {
  private readonly databases = new Map<string, Promise<IDBDatabase | null>>();

  async read<T>(userId: string, key: string): Promise<T | undefined> {
    try {
      const db = await this.open(userId);
      if (!db) {
        return undefined;
      }
      return (await done(db.transaction(STORE).objectStore(STORE).get(key))) as T | undefined;
    } catch {
      return undefined;
    }
  }

  async write(userId: string, key: string, value: unknown): Promise<void> {
    try {
      const db = await this.open(userId);
      if (db) {
        await done(db.transaction(STORE, 'readwrite').objectStore(STORE).put(value, key));
      }
    } catch {
      // The next visit reads from the server instead.
    }
  }

  async readMedia(userId: string, key: string): Promise<Blob | undefined> {
    try {
      const cache = await openMedia(userId);
      const response = await cache?.match(mediaUrl(key));
      return response ? await response.blob() : undefined;
    } catch {
      return undefined;
    }
  }

  async writeMedia(userId: string, key: string, blob: Blob): Promise<void> {
    try {
      const cache = await openMedia(userId);
      await cache?.put(mediaUrl(key), new Response(blob, { headers: { 'Content-Type': blob.type } }));
    } catch {
      // The next visit reads from the server instead.
    }
  }

  /** Drops content that left the member's Catalog, and image files from older versions. */
  async retain(userId: string, versions: ReadonlyMap<string, string>): Promise<void> {
    try {
      const db = await this.open(userId);
      if (db) {
        const store = db.transaction(STORE, 'readwrite').objectStore(STORE);
        for (const key of await done(store.getAllKeys())) {
          const [, contentId] = String(key).split(':');
          if (contentId && !versions.has(contentId)) {
            store.delete(key);
          }
        }
      }
      const cache = await openMedia(userId);
      for (const request of (await cache?.keys()) ?? []) {
        const url = new URL(request.url);
        const contentId = url.pathname.split('/').at(-3) ?? '';
        if (versions.get(contentId) !== url.searchParams.get('v')) {
          await cache?.delete(request);
        }
      }
    } catch {
      // Stale entries are removed after the next successful Catalog check.
    }
  }

  async clear(userId: string): Promise<void> {
    try {
      const db = await this.open(userId);
      if (db) {
        await done(db.transaction(STORE, 'readwrite').objectStore(STORE).clear());
      }
    } catch {
      // Continue so image files are still removed.
    }
    try {
      if (typeof caches !== 'undefined') {
        await caches.delete(mediaCacheName(userId));
      }
    } catch {
      // Storage is unavailable, so there is nothing to remove.
    }
  }

  private open(userId: string): Promise<IDBDatabase | null> {
    let database = this.databases.get(userId);
    if (!database) {
      database = openDatabase(`ng-den.${userId}`);
      this.databases.set(userId, database);
    }
    return database;
  }
}

/** The version is part of the key, so a changed image never reuses an old file. */
export function mediaKey(
  contentId: string,
  variant: string,
  order: number,
  version: string,
): string {
  return `${contentId}/${variant}/${order}?v=${encodeURIComponent(version)}`;
}

function mediaUrl(key: string): string {
  return new URL(`/__media/${key}`, location.origin).href;
}

function mediaCacheName(userId: string): string {
  return `ng-den.media.${userId}`;
}

async function openMedia(userId: string): Promise<Cache | null> {
  return typeof caches === 'undefined' ? null : caches.open(mediaCacheName(userId));
}

function openDatabase(name: string): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') {
    return Promise.resolve(null);
  }
  return new Promise((resolve) => {
    try {
      const request = indexedDB.open(name, 1);
      request.onupgradeneeded = () => request.result.createObjectStore(STORE);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

function done<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
