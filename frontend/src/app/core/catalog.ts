import { HttpClient } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, readApiError } from './api';
import { findImageGroup, groupCatalogImages } from './image-groups';
import {
  CatalogFile,
  CatalogItem,
  CatalogManifest,
  CatalogPartition,
  GalleryCard,
  TagCount,
  TagStatsFile,
} from './models';
import { mergeTagStats } from './tags';

@Service()
export class Catalog {
  private readonly http = inject(HttpClient);
  private readonly articlesState = signal<CatalogItem[]>([]);
  private readonly imagesState = signal<CatalogItem[]>([]);
  private readonly loadingState = signal(false);
  private readonly imagesLoadingState = signal(false);
  private readonly articlesLoadingState = signal(false);
  private readonly errorState = signal<string | null>(null);
  private readonly loadedState = signal(false);
  private readonly imagesLoadedState = signal(false);
  private readonly articlesLoadedState = signal(false);
  private readonly tagStatsState = signal<Record<string, TagCount>>({});
  private loadInFlight: Promise<void> | null = null;

  readonly articles = this.articlesState.asReadonly();
  readonly images = this.imagesState.asReadonly();
  readonly imageCards = computed(() => groupCatalogImages(this.imagesState()));
  readonly loading = this.loadingState.asReadonly();
  readonly imagesLoading = this.imagesLoadingState.asReadonly();
  readonly articlesLoading = this.articlesLoadingState.asReadonly();
  readonly error = this.errorState.asReadonly();
  readonly loaded = this.loadedState.asReadonly();
  readonly imagesLoaded = this.imagesLoadedState.asReadonly();
  readonly articlesLoaded = this.articlesLoadedState.asReadonly();
  readonly tagStats = this.tagStatsState.asReadonly();
  readonly isEmpty = computed(
    () => this.loadedState() && this.articlesState().length === 0 && this.imagesState().length === 0,
  );

  load(): Promise<void> {
    if (this.loadInFlight) {
      return this.loadInFlight;
    }
    this.loadInFlight = this.loadCatalog().finally(() => {
      this.loadInFlight = null;
    });
    return this.loadInFlight;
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

  private async loadCatalog(): Promise<void> {
    this.loadingState.set(true);
    this.imagesLoadingState.set(true);
    this.articlesLoadingState.set(true);
    this.errorState.set(null);
    try {
      const [familyManifest, privateManifest] = await Promise.all([
        this.loadManifest('family'),
        this.loadManifest('private'),
      ]);
      const imagesTask = this.loadKind('images', familyManifest, privateManifest).then((items) => {
        this.imagesState.set(sortByCreatedAt(items));
        this.imagesLoadedState.set(true);
        this.imagesLoadingState.set(false);
      });
      const articlesTask = this.loadKind('articles', familyManifest, privateManifest).then((items) => {
        this.articlesState.set(sortByCreatedAt(items));
        this.articlesLoadedState.set(true);
        this.articlesLoadingState.set(false);
      });
      const statsTask = this.loadTagStats().then((stats) => {
        this.tagStatsState.set(stats);
      });
      await Promise.all([imagesTask, articlesTask, statsTask]);
      this.loadedState.set(true);
    } catch (error) {
      this.errorState.set(readApiError(error, '無法載入目錄'));
    } finally {
      this.loadingState.set(false);
      this.imagesLoadingState.set(false);
      this.articlesLoadingState.set(false);
    }
  }

  private async loadKind(
    kind: 'articles' | 'images',
    familyManifest: CatalogManifest,
    privateManifest: CatalogManifest,
  ): Promise<CatalogItem[]> {
    const [familyItems, privateItems] = await Promise.all([
      this.loadFiles('family', kind, familyManifest),
      this.loadFiles('private', kind, privateManifest),
    ]);
    return [...familyItems, ...privateItems];
  }

  private async loadTagStats(): Promise<Record<string, TagCount>> {
    const [family, privateStats] = await Promise.all([
      this.loadTagStatsFile('family'),
      this.loadTagStatsFile('private'),
    ]);
    return mergeTagStats(family, privateStats);
  }

  private async loadTagStatsFile(partition: CatalogPartition): Promise<Record<string, TagCount>> {
    try {
      const payload = await firstValueFrom(
        this.http.get<TagStatsFile>(apiUrl(`/api/v1/catalog/${partition}/tag-stats.json`)),
      );
      return payload.tags ?? {};
    } catch (error) {
      if (isNotFound(error) || isBadRequest(error)) {
        return {};
      }
      throw error;
    }
  }

  private loadManifest(partition: CatalogPartition): Promise<CatalogManifest> {
    return firstValueFrom(
      this.http.get<CatalogManifest>(apiUrl(`/api/v1/catalog/${partition}/manifest`)),
    );
  }

  private async loadFiles(
    partition: CatalogPartition,
    kind: 'articles' | 'images',
    manifest: CatalogManifest,
  ): Promise<CatalogItem[]> {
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

function isBadRequest(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'status' in error && error.status === 400;
}
