import { Location } from '@angular/common';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { Catalog } from '../../core/catalog';
import { Library } from '../../core/library';
import { Media } from '../../core/media';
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

describe('ImageDetail full screen', () => {
  const members = [1, 2, 3].map((order) => ({ ...CATALOG_ITEM, id: `img_${order}` }));
  let fixture: ComponentFixture<ImageDetail>;
  let location: Location;
  let startPath: string;

  beforeEach(async () => {
    // jsdom has no modal dialogs.
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    Element.prototype.scrollTo = vi.fn();
    const detail = (id: string) => ({ ...DETAIL, catalog: { ...CATALOG_ITEM, id } });
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: Media, useValue: { objectUrl: async (id: string) => `blob:${id}` } },
        {
          provide: Library,
          useValue: { peekImage: detail, image: async (id: string) => detail(id) },
        },
        {
          provide: Catalog,
          useValue: {
            imagesLoaded: () => true,
            load: async () => undefined,
            imageGroupFor: () => ({ cover: members[0], members, count: members.length }),
          },
        },
      ],
    });
    location = TestBed.inject(Location);
    location.go('/gallery');
    location.go('/gallery/img_1');
    startPath = location.path();
    fixture = TestBed.createComponent(ImageDetail);
    fixture.componentRef.setInput('id', 'img_1');
    document.body.append(fixture.nativeElement);
    await fixture.whenStable();
  });

  afterEach(() => {
    fixture.nativeElement.remove();
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
    Reflect.deleteProperty(Element.prototype, 'scrollTo');
  });

  const dialog = () => fixture.nativeElement.querySelector('dialog') as HTMLDialogElement | null;
  const openers = () =>
    [...fixture.nativeElement.querySelectorAll('.open')] as HTMLButtonElement[];

  async function open(): Promise<void> {
    openers()[fixture.componentInstance['index']()].click();
    await fixture.whenStable();
  }

  async function expectClosedOnSamePage(): Promise<void> {
    await vi.waitFor(async () => {
      await fixture.whenStable();
      expect(dialog()).toBeNull();
      expect(location.getState() ?? {}).not.toHaveProperty('imageFullscreen');
    });
    expect(location.path()).toBe(startPath);
  }

  it('opens on tap and closes on the next tap without leaving the page', async () => {
    await open();
    expect(dialog()?.open).toBe(true);
    expect(location.path()).toBe(startPath);

    fixture.nativeElement.querySelector('.track').click();
    await expectClosedOnSamePage();
    expect(document.activeElement).toBe(openers()[0]);
  });

  it('closes on the back button and can open again', async () => {
    await open();
    location.back();
    await expectClosedOnSamePage();

    await open();
    expect(dialog()?.open).toBe(true);
  });

  it('closes on Esc', async () => {
    await open();
    dialog()?.dispatchEvent(new Event('cancel', { cancelable: true }));
    await expectClosedOnSamePage();
  });

  it('changes image with the arrow keys and keeps it after closing', async () => {
    await open();
    dialog()?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    await fixture.whenStable();
    expect(dialog()?.textContent).toContain('2 / 3');

    fixture.nativeElement.querySelector('.track').click();
    await expectClosedOnSamePage();
    expect(fixture.nativeElement.querySelector('.pager p').textContent).toBe('2 / 3');
    expect(document.activeElement).toBe(openers()[1]);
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
