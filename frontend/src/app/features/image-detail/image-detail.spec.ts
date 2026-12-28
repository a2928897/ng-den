import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { Catalog } from '../../core/catalog';
import { CatalogItem, ImageDetail as ImageDetailModel } from '../../core/models';
import { ImageDetail } from './image-detail';

const IMAGE_ID = 'img_01TESTTESTTESTTESTTESTTEST';

const CATALOG_ITEM: CatalogItem = {
  id: IMAGE_ID,
  type: 'image',
  title: '快取圖片',
  createdAt: '2026-12-25T00:00:00+08:00',
  updatedAt: '2026-12-25T00:00:00+08:00',
  tags: [],
  source: 'meta-muse',
  caption: '封面說明',
};

const DETAIL: ImageDetailModel = {
  catalog: CATALOG_ITEM,
  meta: { description: 'cached description' },
};

describe('ImageDetail', () => {
  let component: ImageDetail;
  let fixture: ComponentFixture<ImageDetail>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ImageDetail],
      providers: [provideHttpClient(), provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(ImageDetail);
    fixture.componentRef.setInput('id', IMAGE_ID);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});

describe('ImageDetail cached reopen', () => {
  let http: HttpTestingController;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ImageDetail],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        {
          provide: Catalog,
          useValue: {
            loaded: () => true,
            loading: () => false,
            imagesLoaded: () => true,
            load: async () => undefined,
            imageGroupFor: () => undefined,
            imageById: () => undefined,
          },
        },
      ],
    }).compileComponents();
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    flushSideRequests(http);
  });

  it('does not enter the loading state when reopening a cached image', async () => {
    const first = TestBed.createComponent(ImageDetail);
    first.componentRef.setInput('id', IMAGE_ID);
    await first.whenStable();

    expect(first.componentInstance['loading']()).toBe(true);
    expectImageRequest(http).flush(DETAIL);
    flushSideRequests(http);
    await vi.waitFor(() => {
      expect(first.componentInstance['image']()?.catalog.title).toBe('快取圖片');
    });
    await first.whenStable();

    expect(first.componentInstance['loading']()).toBe(false);
    expect(first.nativeElement.textContent).toContain('快取圖片');
    first.destroy();

    const second = TestBed.createComponent(ImageDetail);
    second.componentRef.setInput('id', IMAGE_ID);
    await second.whenStable();

    expect(second.componentInstance['loading']()).toBe(false);
    expect(second.nativeElement.querySelector('app-page-status')?.textContent ?? '').not.toContain(
      '載入中…',
    );
    expect(second.nativeElement.textContent).toContain('快取圖片');
    expect(second.nativeElement.querySelector('.detail')).toBeTruthy();
    expect(imageRequests(http)).toEqual([]);
    second.destroy();
  });
});

function expectImageRequest(http: HttpTestingController) {
  return http.expectOne((request) => request.url.endsWith(`/api/v1/images/${IMAGE_ID}`));
}

function imageRequests(http: HttpTestingController) {
  return http.match((request) => request.url.endsWith(`/api/v1/images/${IMAGE_ID}`));
}

function flushSideRequests(http: HttpTestingController): void {
  http.match(() => true).forEach((request) => {
    if (request.cancelled || request.request.url.includes('/api/v1/images/')) {
      return;
    }
    request.flush(request.request.responseType === 'blob' ? new Blob() : { members: [] });
  });
}
