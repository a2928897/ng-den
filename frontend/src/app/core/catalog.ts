import { HttpClient } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, readApiError } from './api';
import { findImageGroup, groupCatalogImages } from './image-groups';
import { CatalogFile, CatalogItem, CatalogManifest, CatalogPartition, GalleryCard } from './models';

@Service()
export class Catalog {
  private readonly http = inject(HttpClient);
  private readonly articlesState = signal<CatalogItem[]>([]);
  private readonly imagesState = signal<CatalogItem[]>([]);
  private readonly loadingState = signal(false);
  private readonly errorState = signal<string | null>(null);
  private readonly loadedState = signal(false);

  readonly articles = this.articlesState.asReadonly();
  readonly images = this.imagesState.asReadonly();
  readonly imageCards = computed(() => groupCatalogImages(this.imagesState()));
  readonly loading = this.loadingState.asReadonly();
  readonly error = this.errorState.asReadonly();
  readonly loaded = this.loadedState.asReadonly();
  readonly isEmpty = computed(
    () => this.loadedState() && this.articlesState().length === 0 && this.imagesState().length === 0,
  );

  async load(): Promise<void> {
    this.loadingState.set(true);
    this.errorState.set(null);
    try {
      const [familyArticles, familyImages, privateArticles, privateImages] = await Promise.all([
        this.loadPartition('family', 'articles'),
        this.loadPartition('family', 'images'),
        this.loadPartition('private', 'articles'),
        this.loadPartition('private', 'images'),
      ]);
      this.articlesState.set(sortByCreatedAt([...familyArticles, ...privateArticles]));
      this.imagesState.set(sortByCreatedAt([...familyImages, ...privateImages]));
      this.loadedState.set(true);
    } catch (error) {
      this.errorState.set(readApiError(error, '無法載入目錄'));
    } finally {
      this.loadingState.set(false);
    }
  }

  articleById(id: string): CatalogItem | undefined {
    return this.articlesState().find((item) => item.id === id);
  }

  imageById(id: string): CatalogItem | undefined {
    return this.imagesState().find((item) => item.id === id);
  }

  imageGroupFor(id: string): GalleryCard | undefined {
    return findImageGroup(this.imagesState(), id);
  }

  private async loadPartition(
    partition: CatalogPartition,
    kind: 'articles' | 'images',
  ): Promise<CatalogItem[]> {
    const manifest = await firstValueFrom(
      this.http.get<CatalogManifest>(apiUrl(`/api/v1/catalog/${partition}/manifest`)),
    );
    const files = (manifest.partitions ?? [])
      .filter((entry) => entry.type === (kind === 'articles' ? 'article' : 'image'))
      .map((entry) => entry.file)
      .filter((file): file is string => typeof file === 'string' && file.length > 0);
    if (files.length === 0) {
      return [];
    }
    const catalogs = await Promise.all(
      files.map((file) =>
        firstValueFrom(
          this.http.get<CatalogFile>(apiUrl(`/api/v1/catalog/${partition}/${file}`)),
        ).catch((error: unknown) => {
          if (isNotFound(error)) {
            return { items: [] } satisfies CatalogFile;
          }
          throw error;
        }),
      ),
    );
    return catalogs.flatMap((catalog) => catalog.items ?? []);
  }
}

function sortByCreatedAt(items: CatalogItem[]): CatalogItem[] {
  return [...items].sort((left, right) => right.createdAt.localeCompare(left.createdAt));
}

function isNotFound(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'status' in error && error.status === 404;
}
