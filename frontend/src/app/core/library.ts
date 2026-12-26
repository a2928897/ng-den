import { HttpClient } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { ArticleDetail, ImageDetail } from './models';

@Service()
export class Library {
  private readonly http = inject(HttpClient);
  private readonly images = new Map<string, ImageDetail>();
  private readonly pendingImages = new Map<string, Promise<ImageDetail>>();

  article(contentId: string): Promise<ArticleDetail> {
    return firstValueFrom(this.http.get<ArticleDetail>(apiUrl(`/api/v1/articles/${contentId}`)));
  }

  peekImage(contentId: string): ImageDetail | undefined {
    return this.images.get(contentId);
  }

  image(contentId: string): Promise<ImageDetail> {
    const cached = this.images.get(contentId);
    if (cached) {
      return Promise.resolve(cached);
    }
    const inflight = this.pendingImages.get(contentId);
    if (inflight) {
      return inflight;
    }
    const request = this.fetchImage(contentId).finally(() => {
      this.pendingImages.delete(contentId);
    });
    this.pendingImages.set(contentId, request);
    return request;
  }

  private async fetchImage(contentId: string): Promise<ImageDetail> {
    const detail = await firstValueFrom(
      this.http.get<ImageDetail>(apiUrl(`/api/v1/images/${contentId}`)),
    );
    this.images.set(contentId, detail);
    return detail;
  }
}
