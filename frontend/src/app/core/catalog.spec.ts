import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Catalog } from './catalog';

describe('Catalog', () => {
  let service: Catalog;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    service = TestBed.inject(Catalog);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
  });

  it('should be created', () => {
    expect(service).toBeTruthy();
  });

  it('reads each partition manifest once and publishes images before articles finish', async () => {
    const pending = service.load();

    const familyManifest = http.expectOne((request) =>
      request.url.endsWith('/api/v1/catalog/family/manifest'),
    );
    const privateManifest = http.expectOne((request) =>
      request.url.endsWith('/api/v1/catalog/private/manifest'),
    );
    familyManifest.flush({
      schemaVersion: 1,
      catalogVersion: 1,
      latestYear: 2026,
      partitions: [
        { type: 'article', year: 2026, file: 'articles-2026.json', revision: 1 },
        { type: 'image', year: 2026, file: 'images-2026.json', revision: 1 },
      ],
    });
    privateManifest.flush({
      schemaVersion: 1,
      catalogVersion: 1,
      latestYear: 2026,
      partitions: [{ type: 'image', year: 2026, file: 'images-2026.json', revision: 1 }],
    });
    await flushCatalogTasks();

    const familyImages = http.expectOne((request) =>
      request.url.endsWith('/api/v1/catalog/family/images-2026.json'),
    );
    const privateImages = http.expectOne((request) =>
      request.url.endsWith('/api/v1/catalog/private/images-2026.json'),
    );
    const familyArticles = http.expectOne((request) =>
      request.url.endsWith('/api/v1/catalog/family/articles-2026.json'),
    );
    http
      .expectOne((request) => request.url.endsWith('/api/v1/catalog/family/tag-stats.json'))
      .flush({ tags: {} });
    http
      .expectOne((request) => request.url.endsWith('/api/v1/catalog/private/tag-stats.json'))
      .flush({ tags: {} });
    familyImages.flush({
      items: [
        {
          id: 'img_new',
          type: 'image',
          title: 'Newest',
          createdAt: '2026-12-26T12:00:00+08:00',
          updatedAt: '2026-12-26T12:00:00+08:00',
          tags: [],
          source: 'test',
        },
      ],
    });
    privateImages.flush({ items: [] });
    await waitFor(() => service.imagesLoaded());

    expect(service.imagesLoaded()).toBe(true);
    expect(service.images()).toHaveLength(1);
    expect(service.articlesLoaded()).toBe(false);
    expect(service.loaded()).toBe(false);

    familyArticles.flush({
      items: [
        {
          id: 'art_new',
          type: 'article',
          title: 'Article',
          createdAt: '2026-12-26T11:00:00+08:00',
          updatedAt: '2026-12-26T11:00:00+08:00',
          tags: [],
          source: 'test',
        },
      ],
    });
    await pending;

    expect(service.articlesLoaded()).toBe(true);
    expect(service.loaded()).toBe(true);
    expect(service.articles()).toHaveLength(1);
    http.expectNone((request) => request.url.endsWith('/api/v1/catalog/family/manifest'));
    http.expectNone((request) => request.url.endsWith('/api/v1/catalog/private/manifest'));
  });
});

async function flushCatalogTasks(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
}

async function waitFor(predicate: () => boolean): Promise<void> {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    if (predicate()) {
      return;
    }
    await Promise.resolve();
  }
}
