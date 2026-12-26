import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Library } from './library';
import { ImageDetail } from './models';

const IMAGE_ID = 'img_01TESTTESTTESTTESTTESTTEST';

const DETAIL: ImageDetail = {
  catalog: {
    id: IMAGE_ID,
    type: 'image',
    title: '快取圖片',
    createdAt: '2026-12-25T00:00:00+08:00',
    updatedAt: '2026-12-25T00:00:00+08:00',
    tags: [],
    source: 'meta-muse',
  },
  meta: { description: 'cached' },
};

describe('Library', () => {
  let library: Library;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    library = TestBed.inject(Library);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
  });

  it('reuses a previously fetched image detail without another request', async () => {
    const first = library.image(IMAGE_ID);
    http.expectOne((request) => request.url.endsWith(`/api/v1/images/${IMAGE_ID}`)).flush(DETAIL);
    await expect(first).resolves.toEqual(DETAIL);

    expect(library.peekImage(IMAGE_ID)).toEqual(DETAIL);
    await expect(library.image(IMAGE_ID)).resolves.toEqual(DETAIL);
    http.expectNone((request) => request.url.endsWith(`/api/v1/images/${IMAGE_ID}`));
  });
});
