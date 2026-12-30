import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { Auth } from './auth';
import { Catalog } from './catalog';
import { Library } from './library';
import { LocalStore, mediaKey } from './local-store';
import { MemoryStore, saveTestSession, TEST_MEMBER, TEST_SESSION, testItem } from './local-store.testing';
import { Media } from './media';

const DAY_1 = '2026-12-26T00:00:00+08:00';
const DAY_2 = '2026-12-27T00:00:00+08:00';
const USER = TEST_MEMBER.userId;

describe('local-first reading', () => {
  let http: HttpTestingController;
  let store: MemoryStore;
  let auth: Auth;
  let catalog: Catalog;

  beforeEach(async () => {
    localStorage.clear();
    saveTestSession();
    store = new MemoryStore();
    store.json.set(`${USER}|catalog`, {
      schemaVersion: 1,
      files: {
        'family/articles-2026.json': {
          kind: 'articles',
          revision: 3,
          items: [testItem('art_a', 'article', DAY_1)],
        },
        'family/images-2026.json': {
          kind: 'images',
          revision: 5,
          items: [testItem('img_a', 'image', DAY_1)],
        },
      },
      tagStats: {},
    });
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: LocalStore, useValue: store },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(Auth);
    catalog = TestBed.inject(Catalog);
    await auth.restore();
    http.expectOne((request) => request.url.endsWith('/auth/refresh')).flush(TEST_SESSION);
    await catalog.hydrate();
  });

  afterEach(() => {
    http.verify();
    localStorage.clear();
    vi.restoreAllMocks();
  });

  const get = (path: string) => http.expectOne((request) => request.url.endsWith(path));

  function flushManifests(imageRevision: number): void {
    get('/family/manifest').flush({
      schemaVersion: 1,
      catalogVersion: 9,
      latestYear: 2026,
      partitions: [
        { type: 'article', year: 2026, file: 'articles-2026.json', revision: 3 },
        { type: 'image', year: 2026, file: 'images-2026.json', revision: imageRevision },
      ],
    });
    get('/private/manifest').flush({
      schemaVersion: 1,
      catalogVersion: 0,
      latestYear: null,
      partitions: [],
    });
  }

  async function flushTagStats(): Promise<void> {
    await vi.waitFor(() => get('/family/tag-stats.json').flush({ tags: {} }));
    get('/private/tag-stats.json').flush({ tags: {} });
  }

  it('shows saved content without a request', () => {
    expect(catalog.loaded()).toBe(true);
    expect(catalog.images().map((item) => item.id)).toEqual(['img_a']);
    expect(catalog.articles().map((item) => item.id)).toEqual(['art_a']);
  });

  it('downloads only the changed Catalog file and saves the result', async () => {
    const pending = catalog.load();
    expect(catalog.images()).toHaveLength(1);
    flushManifests(6);
    await flushTagStats();
    http.expectNone((request) => request.url.endsWith('/articles-2026.json'));
    get('/images-2026.json').flush({
      revision: 6,
      items: [testItem('img_a', 'image', DAY_1), testItem('img_b', 'image', DAY_2)],
    });
    await pending;

    expect(catalog.images().map((item) => item.id)).toEqual(['img_b', 'img_a']);
    expect(catalog.articles().map((item) => item.id)).toEqual(['art_a']);
    await vi.waitFor(() => expect(store.retained?.get('img_b')).toBe(DAY_2));
    expect([...(store.retained?.keys() ?? [])].sort()).toEqual(['art_a', 'img_a', 'img_b']);
    expect(store.json.get(`${USER}|catalog`)).toMatchObject({
      files: { 'family/images-2026.json': { revision: 6 } },
    });
  });

  it('keeps saved content on screen when the check fails', async () => {
    const pending = catalog.load();
    get('/family/manifest').error(new ProgressEvent('error'));
    get('/private/manifest');
    await pending;

    expect(catalog.error()).toBeNull();
    expect(catalog.updateFailed()).toBe(true);
    expect(catalog.images()).toHaveLength(1);
  });

  it('reports the outcome of a manual refresh', async () => {
    let pending = catalog.refresh();
    flushManifests(5);
    await flushTagStats();
    await expect(pending).resolves.toBe('unchanged');

    pending = catalog.refresh();
    flushManifests(6);
    await flushTagStats();
    get('/images-2026.json').flush({ revision: 6, items: [testItem('img_b', 'image', DAY_2)] });
    await expect(pending).resolves.toBe('updated');

    pending = catalog.refresh();
    get('/family/manifest').error(new ProgressEvent('error'));
    get('/private/manifest');
    await expect(pending).resolves.toBe('failed');
  });

  it('forgets the Catalog on sign-out and ignores late responses', async () => {
    const pending = catalog.load();
    auth.clearSession();
    flushManifests(6);
    await pending;

    expect(catalog.loaded()).toBe(false);
    expect(catalog.images()).toEqual([]);
    expect(catalog.articles()).toEqual([]);
    expect(store.json.size).toBe(0);
  });

  it('reads an unchanged article from the device and refetches a changed one', async () => {
    const library = TestBed.inject(Library);
    const saved = { catalog: testItem('art_a', 'article', DAY_1), meta: {}, markdown: '已存' };
    store.json.set(`${USER}|article:art_a`, saved);
    await expect(library.article('art_a')).resolves.toEqual(saved);

    store.json.set(`${USER}|article:art_a`, {
      ...saved,
      catalog: testItem('art_a', 'article', '2026-12-01T00:00:00+08:00'),
    });
    const pending = library.article('art_a');
    const fresh = { ...saved, markdown: '更新' };
    await vi.waitFor(() => get('/api/v1/articles/art_a').flush(fresh));
    await expect(pending).resolves.toEqual(fresh);
    expect(store.json.get(`${USER}|article:art_a`)).toEqual(fresh);
  });

  it('downloads an image once, then reads it from the device', async () => {
    URL.createObjectURL ??= () => '';
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test');
    const media = TestBed.inject(Media);
    const pending = media.objectUrl('img_a', 'thumb');
    await vi.waitFor(() => get('/api/v1/media/img_a/thumb').flush(new Blob(['x'])));
    await expect(pending).resolves.toBe('blob:test');
    expect(store.media.has(`${USER}|${mediaKey('img_a', 'thumb', 1, DAY_1)}`)).toBe(true);

    media['urls'].clear();
    await expect(media.objectUrl('img_a', 'thumb')).resolves.toBe('blob:test');
    http.expectNone((request) => request.url.includes('/api/v1/media/'));
  });
});
