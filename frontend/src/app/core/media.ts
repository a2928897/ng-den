import { HttpClient } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { Auth } from './auth';
import { Catalog } from './catalog';
import { LocalStore, mediaKey } from './local-store';
import { MediaVariant } from './models';

@Service()
export class Media {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(Auth);
  private readonly catalog = inject(Catalog);
  private readonly localStore = inject(LocalStore);
  private readonly urls = new Map<string, string>();
  private readonly pending = new Map<string, Promise<string>>();

  constructor() {
    this.auth.onSessionEnd(() => {
      for (const url of this.urls.values()) {
        URL.revokeObjectURL(url);
      }
      this.urls.clear();
      this.pending.clear();
    });
  }

  async objectUrl(
    contentId: string,
    variant: MediaVariant,
    order?: number,
  ): Promise<string> {
    const version = this.catalog.imageById(contentId)?.updatedAt ?? '';
    const key = mediaKey(contentId, variant, order ?? 1, version);
    const cached = this.urls.get(key);
    if (cached) {
      return cached;
    }
    const inflight = this.pending.get(key);
    if (inflight) {
      return inflight;
    }
    const params = order && order > 1 ? `?order=${order}` : '';
    const path = `/api/v1/media/${contentId}/${variant}${params}`;
    const request = this.fetchObjectUrl(path, key, version !== '');
    this.pending.set(key, request);
    try {
      return await request;
    } finally {
      if (this.pending.get(key) === request) {
        this.pending.delete(key);
      }
    }
  }

  /** Only images listed in the Catalog are saved, because their version is known. */
  private async fetchObjectUrl(path: string, key: string, versioned: boolean): Promise<string> {
    const userId = this.auth.member()?.userId;
    let blob =
      userId && versioned ? await this.localStore.readMedia(userId, key) : undefined;
    if (!blob) {
      blob = await firstValueFrom(this.http.get(apiUrl(path), { responseType: 'blob' }));
      if (userId && versioned && this.auth.member()?.userId === userId) {
        void this.localStore.writeMedia(userId, key, blob);
      }
    }
    const url = URL.createObjectURL(blob);
    if (this.auth.member()?.userId === userId) {
      this.urls.set(key, url);
    }
    return url;
  }
}
