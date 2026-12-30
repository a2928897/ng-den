import { HttpClient } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, readApiError } from './api';
import { Auth } from './auth';
import { findImageGroup, groupCatalogImages } from './image-groups';
import { LocalStore } from './local-store';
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

type CatalogKind = 'articles' | 'images';

interface StoredCatalogFile {
  kind: CatalogKind;
  revision: number;
  items: CatalogItem[];
}

type StoredCatalogFiles = Record<string, StoredCatalogFile>;

interface CatalogSnapshot {
  schemaVersion: 1;
  files: StoredCatalogFiles;
  tagStats: Record<string, TagCount>;
}

const SNAPSHOT_KEY = 'catalog';

@Service()
export class Catalog {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(Auth);
  private readonly localStore = inject(LocalStore);
  private readonly articlesState = signal<CatalogItem[]>([]);
  private readonly imagesState = signal<CatalogItem[]>([]);
  private readonly loadingState = signal(false);
  private readonly imagesLoadingState = signal(false);
  private readonly articlesLoadingState = signal(false);
  private readonly errorState = signal<string | null>(null);
  private readonly updateFailedState = signal(false);
  private readonly loadedState = signal(false);
  private readonly imagesLoadedState = signal(false);
  private readonly articlesLoadedState = signal(false);
  private readonly tagStatsState = signal<Record<string, TagCount>>({});
  private files: StoredCatalogFiles = {};
  private loadInFlight: Promise<void> | null = null;
  /** Changes when the session ends, so late responses for the previous member are ignored. */
  private session = 0;

  readonly articles = this.articlesState.asReadonly();
  readonly images = this.imagesState.asReadonly();
  readonly imageCards = computed(() => groupCatalogImages(this.imagesState()));
  readonly loading = this.loadingState.asReadonly();
  readonly imagesLoading = this.imagesLoadingState.asReadonly();
  readonly articlesLoading = this.articlesLoadingState.asReadonly();
  readonly error = this.errorState.asReadonly();
  /** The last check failed, and the saved content is still on screen. */
  readonly updateFailed = this.updateFailedState.asReadonly();
  readonly loaded = this.loadedState.asReadonly();
  readonly imagesLoaded = this.imagesLoadedState.asReadonly();
  readonly articlesLoaded = this.articlesLoadedState.asReadonly();
  readonly tagStats = this.tagStatsState.asReadonly();
  readonly isEmpty = computed(
    () => this.loadedState() && this.articlesState().length === 0 && this.imagesState().length === 0,
  );

  constructor() {
    this.auth.onSessionEnd(() => this.reset());
  }

  /** Shows the Catalog saved on this device. Does not contact the server. */
  async hydrate(): Promise<void> {
    const userId = this.auth.member()?.userId;
    const session = this.session;
    if (!userId) {
      return;
    }
    const snapshot = await this.localStore.read<CatalogSnapshot>(userId, SNAPSHOT_KEY);
    if (
      snapshot?.schemaVersion !== 1 ||
      session !== this.session ||
      this.imagesLoadedState() ||
      this.articlesLoadedState()
    ) {
      return;
    }
    this.files = snapshot.files;
    this.publish('images', snapshot.files);
    this.publish('articles', snapshot.files);
    this.tagStatsState.set(snapshot.tagStats);
    this.loadedState.set(true);
  }

  /** Checks the server and downloads only the Catalog files that changed. */
  load(): Promise<void> {
    if (this.loadInFlight) {
      return this.loadInFlight;
    }
    const request = this.loadCatalog().finally(() => {
      if (this.loadInFlight === request) {
        this.loadInFlight = null;
      }
    });
    this.loadInFlight = request;
    return request;
  }

  /** Runs the same check as `load()` and reports what happened. */
  async refresh(): Promise<'updated' | 'unchanged' | 'failed'> {
    const session = this.session;
    const content = () => JSON.stringify([this.articlesState(), this.imagesState()]);
    const before = content();
    await this.load();
    if (session !== this.session || this.errorState() || this.updateFailedState()) {
      return 'failed';
    }
    return content() === before ? 'unchanged' : 'updated';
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
    const session = this.session;
    this.loadingState.set(true);
    this.imagesLoadingState.set(true);
    this.articlesLoadingState.set(true);
    this.errorState.set(null);
    this.updateFailedState.set(false);
    try {
      const [familyManifest, privateManifest] = await Promise.all([
        this.loadManifest('family'),
        this.loadManifest('private'),
      ]);
      if (session !== this.session) {
        return;
      }
      const loadKind = (kind: CatalogKind) =>
        this.loadKind(kind, familyManifest, privateManifest).then((files) => {
          if (session === this.session) {
            this.publish(kind, files);
          }
          return files;
        });
      const [images, articles, tagStats] = await Promise.all([
        loadKind('images'),
        loadKind('articles'),
        this.loadTagStats(),
      ]);
      if (session !== this.session) {
        return;
      }
      this.files = { ...images, ...articles };
      this.tagStatsState.set(tagStats);
      this.loadedState.set(true);
      void this.save(tagStats);
    } catch (error) {
      if (session !== this.session) {
        return;
      }
      if (this.loadedState()) {
        this.updateFailedState.set(true);
      } else {
        this.errorState.set(readApiError(error, '無法載入目錄'));
      }
    } finally {
      if (session === this.session) {
        this.loadingState.set(false);
        this.imagesLoadingState.set(false);
        this.articlesLoadingState.set(false);
      }
    }
  }

  private publish(kind: CatalogKind, files: StoredCatalogFiles): void {
    const items = sortByCreatedAt(
      Object.values(files)
        .filter((file) => file.kind === kind)
        .flatMap((file) => file.items),
    );
    if (kind === 'images') {
      this.imagesState.set(items);
      this.imagesLoadedState.set(true);
      this.imagesLoadingState.set(false);
    } else {
      this.articlesState.set(items);
      this.articlesLoadedState.set(true);
      this.articlesLoadingState.set(false);
    }
  }

  private async save(tagStats: Record<string, TagCount>): Promise<void> {
    const userId = this.auth.member()?.userId;
    if (!userId) {
      return;
    }
    const session = this.session;
    const versions = new Map(
      [...this.imagesState(), ...this.articlesState()].map((item) => [item.id, item.updatedAt]),
    );
    const snapshot: CatalogSnapshot = { schemaVersion: 1, files: this.files, tagStats };
    await this.localStore.write(userId, SNAPSHOT_KEY, snapshot);
    if (session === this.session) {
      await this.localStore.retain(userId, versions);
    }
  }

  private reset(): void {
    this.session += 1;
    this.files = {};
    this.loadInFlight = null;
    this.articlesState.set([]);
    this.imagesState.set([]);
    this.tagStatsState.set({});
    this.loadedState.set(false);
    this.imagesLoadedState.set(false);
    this.articlesLoadedState.set(false);
    this.loadingState.set(false);
    this.imagesLoadingState.set(false);
    this.articlesLoadingState.set(false);
    this.errorState.set(null);
    this.updateFailedState.set(false);
  }

  private async loadKind(
    kind: CatalogKind,
    familyManifest: CatalogManifest,
    privateManifest: CatalogManifest,
  ): Promise<StoredCatalogFiles> {
    const [familyFiles, privateFiles] = await Promise.all([
      this.loadFiles('family', kind, familyManifest),
      this.loadFiles('private', kind, privateManifest),
    ]);
    return { ...familyFiles, ...privateFiles };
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
    kind: CatalogKind,
    manifest: CatalogManifest,
  ): Promise<StoredCatalogFiles> {
    const entries = (manifest.partitions ?? [])
      .filter((entry) => entry.type === (kind === 'articles' ? 'article' : 'image'))
      .filter((entry) => typeof entry.file === 'string' && entry.file.length > 0);
    const files = await Promise.all(
      entries.map(async (entry): Promise<[string, StoredCatalogFile]> => {
        const key = `${partition}/${entry.file}`;
        const saved = this.files[key];
        if (saved && entry.revision > 0 && saved.revision === entry.revision) {
          return [key, saved];
        }
        return [key, await this.loadFile(key, kind)];
      }),
    );
    return Object.fromEntries(files);
  }

  private async loadFile(key: string, kind: CatalogKind): Promise<StoredCatalogFile> {
    try {
      const catalog = await firstValueFrom(
        this.http.get<CatalogFile>(apiUrl(`/api/v1/catalog/${key}`)),
      );
      // Keep the revision of the downloaded file, not the manifest's, so a file
      // that lags behind its manifest is downloaded again on the next check.
      return { kind, revision: catalog.revision ?? 0, items: catalog.items ?? [] };
    } catch (error) {
      if (isNotFound(error)) {
        return { kind, revision: 0, items: [] };
      }
      throw error;
    }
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
