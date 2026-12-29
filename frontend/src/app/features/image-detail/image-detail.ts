import { Location } from '@angular/common';
import {
  afterNextRender,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  Injector,
  input,
  OnInit,
  signal,
  untracked,
  viewChild,
  viewChildren,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { readApiError } from '../../core/api';
import { Catalog } from '../../core/catalog';
import { groupOrderOf } from '../../core/image-groups';
import { Layout } from '../../core/layout';
import { Library } from '../../core/library';
import { ImageDetail as ImageDetailModel } from '../../core/models';
import { ImageHeading } from '../../shared/image-heading/image-heading';
import { InteractionPanel } from '../../shared/interaction-panel/interaction-panel';
import { MarkdownView } from '../../shared/markdown-view/markdown-view';
import { PageStatus } from '../../shared/page-status/page-status';
import { ProtectedImage } from '../../shared/protected-image/protected-image';
import { Tap } from '../../shared/tap/tap';
import { ImageFullscreen, ViewerSlide } from './image-fullscreen/image-fullscreen';

/** Marks the history entry that the back button removes to leave full screen. */
const FULLSCREEN_ENTRY = 'imageFullscreen';

@Component({
  selector: 'app-image-detail',
  imports: [
    RouterLink,
    ImageFullscreen,
    ImageHeading,
    InteractionPanel,
    MarkdownView,
    PageStatus,
    ProtectedImage,
    Tap,
  ],
  templateUrl: './image-detail.html',
  styleUrl: './image-detail.scss',
  host: {
    '(keydown)': 'onKeydown($event)',
    '(document:keydown)': 'usingPointer.set(false)',
    '(document:pointerdown)': 'usingPointer.set(true)',
  },
})
export class ImageDetail implements OnInit {
  private readonly library = inject(Library);
  private readonly catalog = inject(Catalog);
  private readonly location = inject(Location);
  private readonly injector = inject(Injector);
  protected readonly layout = inject(Layout);
  readonly id = input.required<string>();
  private readonly carousel = viewChild<ElementRef<HTMLElement>>('carousel');
  private readonly openers = viewChildren<ElementRef<HTMLButtonElement>>('opener');

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly image = signal<ImageDetailModel | null>(null);
  protected readonly slides = signal<ViewerSlide[]>([]);
  protected readonly index = signal(0);
  /** Starts open after a reload in full screen, because the history entry is still there. */
  protected readonly fullscreen = signal(isFullscreenEntry(this.location.getState()));
  /** Safari shows a focus ring when focus moves in code, even after a tap. This hides it. */
  protected readonly usingPointer = signal(false);
  /** True from closing until the browser has removed the history entry. */
  private leavingEntry = false;

  private readonly detailCache = new Map<string, ImageDetailModel>();

  protected readonly currentSlide = computed(() => this.slides()[this.index()] ?? null);
  protected readonly imageCount = computed(() => this.slides().length || 1);
  protected readonly description = computed(() => {
    const meta = this.image()?.meta ?? {};
    const grouped = this.mergedFrameMeta();
    const value = grouped?.['description'] ?? meta['description'];
    return typeof value === 'string' ? value : '';
  });
  protected readonly caption = computed(() => {
    const meta = this.image()?.meta ?? {};
    const grouped = this.mergedFrameMeta();
    const value = grouped?.['caption'] ?? meta['caption'] ?? this.currentSlide()?.catalog.caption;
    return typeof value === 'string' ? value : '';
  });
  protected readonly alt = computed(() => {
    const meta = this.image()?.meta ?? {};
    const grouped = this.mergedFrameMeta();
    const value =
      grouped?.['alt'] ??
      meta['alt'] ??
      this.currentSlide()?.catalog.alt ??
      this.currentSlide()?.catalog.title;
    return typeof value === 'string' ? value : '';
  });
  protected readonly title = computed(() => {
    const grouped = this.mergedFrameMeta();
    const meta = this.image()?.meta ?? {};
    const value =
      grouped?.['title'] ??
      meta['title'] ??
      this.image()?.catalog.title ??
      this.currentSlide()?.catalog.title;
    return typeof value === 'string' ? value : '';
  });
  protected readonly createdAt = computed(
    () => this.currentSlide()?.catalog.createdAt ?? this.image()?.catalog.createdAt ?? '',
  );
  protected readonly tags = computed(() => {
    const seen = new Set<string>();
    const tags: string[] = [];
    const image = this.image();
    const sources = this.slides().length
      ? this.slides().map((slide) => slide.catalog)
      : image
        ? [image.catalog]
        : [];
    for (const item of sources) {
      for (const tag of item.tags ?? []) {
        const normalized = tag.trim();
        if (normalized && !seen.has(normalized)) {
          seen.add(normalized);
          tags.push(normalized);
        }
      }
    }
    return tags;
  });

  constructor() {
    effect(() => {
      this.id();
      // Untracked: a background Catalog update must not move the open slide.
      untracked(() => void this.reload());
    });
    const popState = this.location.subscribe((event) => this.onPopState(event.state));
    inject(DestroyRef).onDestroy(() => popState.unsubscribe());
  }

  ngOnInit(): void {
    this.showCachedIfReady();
  }

  protected async reload(): Promise<void> {
    this.error.set(null);
    if (this.showCachedIfReady()) {
      return;
    }
    this.loading.set(true);
    this.detailCache.clear();
    try {
      if (!this.catalog.imagesLoaded()) {
        await this.catalog.load();
      }
      if (this.showCachedIfReady()) {
        return;
      }
      const opened = await this.library.image(this.id());
      this.applyOpened(opened);
      queueMicrotask(() => this.scrollToIndex(this.index(), false));
    } catch (error) {
      this.image.set(null);
      this.slides.set([]);
      this.error.set(readApiError(error, '無法載入圖片'));
    } finally {
      this.loading.set(false);
    }
  }

  protected previous(): void {
    this.goTo(this.index() - 1);
  }

  protected next(): void {
    this.goTo(this.index() + 1);
  }

  protected goTo(nextIndex: number): void {
    const bounded = Math.min(this.imageCount() - 1, Math.max(0, nextIndex));
    if (bounded === this.index() && this.image()) {
      this.scrollToIndex(bounded, true);
      return;
    }
    this.select(bounded);
    this.scrollToIndex(bounded, true);
  }

  protected select(index: number): void {
    this.index.set(index);
    void this.showSlide(index);
  }

  protected openFullscreen(): void {
    if (this.fullscreen() || this.leavingEntry) {
      return;
    }
    const state = this.location.getState();
    this.location.go(this.location.path(true), '', {
      ...(typeof state === 'object' ? state : null),
      [FULLSCREEN_ENTRY]: true,
    });
    this.fullscreen.set(true);
  }

  protected closeFullscreen(): void {
    if (!this.fullscreen()) {
      return;
    }
    this.hideFullscreen();
    this.leavingEntry = true;
    this.location.back();
  }

  protected onCarouselScroll(event: Event): void {
    const track = event.target;
    // Full screen selects the image while it is open.
    if (this.fullscreen() || !(track instanceof HTMLElement) || track.clientWidth === 0) {
      return;
    }
    const nextIndex = Math.round(track.scrollLeft / track.clientWidth);
    if (nextIndex !== this.index() && nextIndex >= 0 && nextIndex < this.imageCount()) {
      this.select(nextIndex);
    }
  }

  protected onKeydown(event: KeyboardEvent): void {
    const target = event.target;
    if (target instanceof HTMLElement && target.closest('input, textarea, [contenteditable="true"]')) {
      return;
    }
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      this.next();
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      this.previous();
    }
  }

  protected slideKey(slide: ViewerSlide): string {
    return `${slide.contentId}:${slide.order}`;
  }

  private onPopState(state: unknown): void {
    this.leavingEntry = false;
    if (isFullscreenEntry(state)) {
      this.fullscreen.set(true);
    } else if (this.fullscreen()) {
      this.hideFullscreen();
    }
  }

  private hideFullscreen(): void {
    this.scrollToIndex(this.index(), false);
    this.fullscreen.set(false);
    afterNextRender(
      () => this.openers()[this.index()]?.nativeElement.focus({ preventScroll: true }),
      { injector: this.injector },
    );
  }

  private showCachedIfReady(): boolean {
    if (!this.catalog.imagesLoaded()) {
      return false;
    }
    const cached = this.library.peekImage(this.id());
    if (!cached) {
      return false;
    }
    this.applyOpened(cached);
    this.loading.set(false);
    queueMicrotask(() => this.scrollToIndex(this.index(), false));
    return true;
  }

  private applyOpened(opened: ImageDetailModel): void {
    this.detailCache.set(opened.catalog.id, opened);
    const slides = this.buildSlides(opened);
    const startMatch = slides.findIndex((slide) => slide.contentId === this.id());
    const start = startMatch < 0 ? 0 : startMatch;
    this.slides.set(slides);
    this.index.set(start === -1 ? 0 : start);
    void this.showSlide(this.index());
  }

  private buildSlides(opened: ImageDetailModel): ViewerSlide[] {
    const group = this.catalog.imageGroupFor(this.id());
    if (group && group.members.length > 1) {
      return group.members.map((member) => ({
        contentId: member.id,
        order: 1,
        catalog: member,
      }));
    }
    const count = opened.catalog.imageCount || group?.count || 1;
    if (count > 1) {
      return Array.from({ length: count }, (_, offset) => ({
        contentId: opened.catalog.id,
        order: offset + 1,
        catalog: opened.catalog,
      }));
    }
    return [
      {
        contentId: opened.catalog.id,
        order: (opened.catalog.imageCount || 1) > 1 ? groupOrderOf(opened.catalog) : 1,
        catalog: opened.catalog,
      },
    ];
  }

  private async showSlide(slideIndex: number): Promise<void> {
    const slide = this.slides()[slideIndex];
    if (!slide) {
      return;
    }
    const cached = this.detailCache.get(slide.contentId) ?? this.library.peekImage(slide.contentId);
    if (cached) {
      this.detailCache.set(slide.contentId, cached);
      this.image.set(cached);
      return;
    }
    try {
      const detail = await this.library.image(slide.contentId);
      this.detailCache.set(slide.contentId, detail);
      if (this.currentSlide()?.contentId === slide.contentId) {
        this.image.set(detail);
      }
    } catch (error) {
      this.error.set(readApiError(error, '無法載入圖片'));
    }
  }

  private mergedFrameMeta(): Record<string, unknown> | null {
    const slide = this.currentSlide();
    const images = this.image()?.meta['images'];
    if (!slide || !Array.isArray(images)) {
      return null;
    }
    const match = images.find(
      (entry) =>
        typeof entry === 'object' &&
        entry !== null &&
        'order' in entry &&
        (entry as { order?: unknown }).order === slide.order,
    );
    return match && typeof match === 'object' ? (match as Record<string, unknown>) : null;
  }

  private scrollToIndex(slideIndex: number, smooth: boolean): void {
    const track = this.carousel()?.nativeElement;
    if (!track) {
      return;
    }
    const left = slideIndex * track.clientWidth;
    if (typeof track.scrollTo === 'function') {
      track.scrollTo({
        left,
        behavior: smooth ? 'smooth' : 'instant',
      });
      return;
    }
    track.scrollLeft = left;
  }
}

function isFullscreenEntry(state: unknown): boolean {
  return typeof state === 'object' && state !== null && FULLSCREEN_ENTRY in state;
}
