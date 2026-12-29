import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { Media } from '../../../core/media';
import { CatalogItem } from '../../../core/models';
import { ImageFullscreen, ViewerSlide } from './image-fullscreen';

const WIDTH = 400;

function slide(order: number): ViewerSlide {
  const catalog: CatalogItem = {
    id: `img_${order}`,
    type: 'image',
    title: `圖片 ${order}`,
    createdAt: '2026-12-25T00:00:00+08:00',
    updatedAt: '2026-12-25T00:00:00+08:00',
    tags: [],
    source: 'mock',
  };
  return { contentId: catalog.id, order: 1, catalog };
}

describe('ImageFullscreen', () => {
  let fixture: ComponentFixture<ImageFullscreen>;
  let track: HTMLElement;
  const closed = vi.fn<() => void>();
  const objectUrl = vi.fn(async (id: string) => `blob:${id}`);
  const scrollTo = vi.fn();

  beforeEach(async () => {
    objectUrl.mockClear();
    scrollTo.mockClear();
    // jsdom has no layout and no modal dialogs.
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    Element.prototype.scrollTo = scrollTo;
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(WIDTH);
    TestBed.configureTestingModule({
      providers: [{ provide: Media, useValue: { objectUrl } }],
    });
    fixture = TestBed.createComponent(ImageFullscreen);
    fixture.componentRef.setInput('slides', [slide(1), slide(2), slide(3)]);
    fixture.componentRef.setInput('index', 1);
    closed.mockClear();
    fixture.componentInstance.closed.subscribe(closed);
    await fixture.whenStable();
    track = fixture.nativeElement.querySelector('.track');
    scrollPast(1);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
    Reflect.deleteProperty(Element.prototype, 'scrollTo');
  });

  function scrollPast(position: number): void {
    track.scrollLeft = position * WIDTH;
    track.dispatchEvent(new Event('scroll'));
  }

  it('opens a labelled modal on the current image, showing it whole', () => {
    const dialog: HTMLDialogElement = fixture.nativeElement.querySelector('dialog');
    expect(dialog.open).toBe(true);
    expect(dialog.getAttribute('aria-label')).toBe('全螢幕圖片');
    expect(scrollTo).toHaveBeenCalledWith({ left: WIDTH, behavior: 'instant' });
    expect(fixture.nativeElement.querySelector('.counter').textContent).toBe('2 / 3');
    expect(fixture.nativeElement.querySelectorAll('.frame.contain')).toHaveLength(3);
  });

  it('asks only for the display images that the detail page already holds', () => {
    expect(objectUrl.mock.calls).toEqual([
      ['img_1', 'display', 1],
      ['img_2', 'display', 1],
      ['img_3', 'display', 1],
    ]);
  });

  it('selects the image a swipe lands on without closing', () => {
    scrollPast(2);
    expect(fixture.componentInstance.index()).toBe(2);
    expect(closed).not.toHaveBeenCalled();
  });

  it('does not select images passed during an animated move', async () => {
    fixture.componentRef.setInput('index', 2);
    await fixture.whenStable();
    expect(scrollTo).toHaveBeenLastCalledWith({ left: 2 * WIDTH, behavior: 'auto' });
    scrollPast(1.1);
    expect(fixture.componentInstance.index()).toBe(2);
    scrollPast(2);
    expect(fixture.componentInstance.index()).toBe(2);
  });

  it('keeps the image in place when the window is resized', () => {
    window.dispatchEvent(new Event('resize'));
    expect(scrollTo).toHaveBeenLastCalledWith({ left: WIDTH, behavior: 'instant' });
  });

  it('asks to close on tap, Esc, and the close button', () => {
    track.click();
    expect(closed).toHaveBeenCalledTimes(1);

    const cancel = new Event('cancel', { cancelable: true });
    fixture.nativeElement.querySelector('dialog').dispatchEvent(cancel);
    expect(cancel.defaultPrevented).toBe(true);
    expect(closed).toHaveBeenCalledTimes(2);

    fixture.nativeElement.querySelector('.close').click();
    expect(closed).toHaveBeenCalledTimes(3);
  });
});
