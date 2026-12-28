import { HttpClient } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { Auth } from './auth';
import { Catalog } from './catalog';
import { LocalStore } from './local-store';
import { ArticleDetail, CatalogItem, ImageDetail } from './models';

@Service()
export class Library {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(Auth);
  private readonly catalog = inject(Catalog);
  private readonly localStore = inject(LocalStore);
  private readonly images = new Map<string, ImageDetail>();
  private readonly pendingImages = new Map<string, Promise<ImageDetail>>();

  constructor() {
    this.auth.onSessionEnd(() => {
      this.images.clear();
      this.pendingImages.clear();
    });
  }

  article(contentId: string): Promise<ArticleDetail> {
    return this.readThrough<ArticleDetail>(
      `article:${contentId}`,
      `/api/v1/articles/${contentId}`,
      this.catalog.articleById(contentId),
    );
  }

  peekImage(contentId: string): ImageDetail | undefined {
    const cached = this.images.get(contentId);
    const current = this.catalog.imageById(contentId);
    return cached && (!current || isCurrent(cached, current)) ? cached : undefined;
  }

  image(contentId: string): Promise<ImageDetail> {
    const cached = this.peekImage(contentId);
    if (cached) {
      return Promise.resolve(cached);
    }
    const inflight = this.pendingImages.get(contentId);
    if (inflight) {
      return inflight;
    }
    const request = this.fetchImage(contentId).finally(() => {
      if (this.pendingImages.get(contentId) === request) {
        this.pendingImages.delete(contentId);
      }
    });
    this.pendingImages.set(contentId, request);
    return request;
  }

  private async fetchImage(contentId: string): Promise<ImageDetail> {
    const userId = this.auth.member()?.userId;
    const detail = await this.readThrough<ImageDetail>(
      `image:${contentId}`,
      `/api/v1/images/${contentId}`,
      this.catalog.imageById(contentId),
    );
    if (this.auth.member()?.userId === userId) {
      this.images.set(contentId, detail);
    }
    return detail;
  }

  /**
   * Uses the copy saved on this device while it matches the Catalog. Content
   * the Catalog does not list always goes to the server, which checks access.
   */
  private async readThrough<T extends { catalog: CatalogItem }>(
    key: string,
    path: string,
    current: CatalogItem | undefined,
  ): Promise<T> {
    const userId = this.auth.member()?.userId;
    if (userId && current) {
      const saved = await this.localStore.read<T>(userId, key);
      if (saved && isCurrent(saved, current)) {
        return saved;
      }
    }
    const detail = await firstValueFrom(this.http.get<T>(apiUrl(path)));
    if (userId && this.auth.member()?.userId === userId) {
      void this.localStore.write(userId, key, detail);
    }
    return detail;
  }
}

function isCurrent(detail: { catalog: CatalogItem }, current: CatalogItem): boolean {
  return detail.catalog.updatedAt === current.updatedAt;
}
