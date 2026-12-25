import { HttpClient } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { MediaVariant } from './models';

@Service()
export class Media {
  private readonly http = inject(HttpClient);
  private readonly urls = new Map<string, string>();
  private readonly pending = new Map<string, Promise<string>>();

  async objectUrl(
    contentId: string,
    variant: MediaVariant,
    order?: number,
  ): Promise<string> {
    const key = `${contentId}:${variant}:${order ?? 1}`;
    const cached = this.urls.get(key);
    if (cached) {
      return cached;
    }
    const inflight = this.pending.get(key);
    if (inflight) {
      return inflight;
    }
    const request = this.fetchObjectUrl(contentId, variant, order, key);
    this.pending.set(key, request);
    try {
      return await request;
    } finally {
      this.pending.delete(key);
    }
  }

  private async fetchObjectUrl(
    contentId: string,
    variant: MediaVariant,
    order: number | undefined,
    key: string,
  ): Promise<string> {
    const params = order && order > 1 ? `?order=${order}` : '';
    const blob = await firstValueFrom(
      this.http.get(apiUrl(`/api/v1/media/${contentId}/${variant}${params}`), {
        responseType: 'blob',
      }),
    );
    const url = URL.createObjectURL(blob);
    this.urls.set(key, url);
    return url;
  }
}
