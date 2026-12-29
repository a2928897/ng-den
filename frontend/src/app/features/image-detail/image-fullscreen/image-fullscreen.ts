import {
  afterRenderEffect,
  Component,
  ElementRef,
  input,
  model,
  output,
  viewChild,
} from '@angular/core';
import { CatalogItem } from '../../../core/models';
import { ProtectedImage } from '../../../shared/protected-image/protected-image';
import { Tap } from '../../../shared/tap/tap';

export interface ViewerSlide {
  contentId: string;
  order: number;
  catalog: CatalogItem;
}

/**
 * Covers the whole viewport with a modal dialog, because iPhone browsers do not
 * offer the Fullscreen API for images. Arrow keys reach the parent, which owns
 * the index.
 */
@Component({
  selector: 'app-image-fullscreen',
  imports: [ProtectedImage, Tap],
  templateUrl: './image-fullscreen.html',
  styleUrl: './image-fullscreen.scss',
  host: {
    '(window:resize)': 'realign()',
  },
})
export class ImageFullscreen {
  readonly slides = input.required<ViewerSlide[]>();
  readonly index = model.required<number>();
  /** Hides the focus styles while the reader uses touch or a mouse. */
  readonly quietFocus = input(false);
  readonly closed = output<void>();

  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  private readonly track = viewChild.required<ElementRef<HTMLElement>>('track');

  /** The slide the track shows, or is scrolling to. */
  private shownIndex = 0;
  /** True while an animated scroll passes over slides that must not be selected. */
  private moving = false;

  constructor() {
    afterRenderEffect(() => {
      const index = this.index();
      const dialog = this.dialog().nativeElement;
      if (!dialog.open) {
        dialog.showModal();
        this.moveTo(index, 'instant');
      } else if (index !== this.shownIndex) {
        // 'auto' follows the stylesheet, which turns smooth scrolling off for reduced motion.
        this.moveTo(index, 'auto');
      }
    });
  }

  protected onScroll(): void {
    const index = this.visibleIndex();
    if (this.moving) {
      this.moving = index !== this.shownIndex;
      return;
    }
    if (index !== this.shownIndex && index >= 0 && index < this.slides().length) {
      this.shownIndex = index;
      this.index.set(index);
    }
  }

  /** A new swipe takes over from an animated scroll. */
  protected onUserScroll(): void {
    this.moving = false;
  }

  protected onCancel(event: Event): void {
    event.preventDefault();
    this.closed.emit();
  }

  protected realign(): void {
    this.moveTo(this.shownIndex, 'instant');
  }

  protected slideKey(slide: ViewerSlide): string {
    return `${slide.contentId}:${slide.order}`;
  }

  private moveTo(index: number, behavior: ScrollBehavior): void {
    const track = this.track().nativeElement;
    this.shownIndex = index;
    this.moving = this.visibleIndex() !== index;
    track.scrollTo({ left: index * track.clientWidth, behavior });
  }

  private visibleIndex(): number {
    const track = this.track().nativeElement;
    return track.clientWidth ? Math.round(track.scrollLeft / track.clientWidth) : this.shownIndex;
  }
}
