import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Media } from '../../core/media';
import { MediaVariant } from '../../core/models';

@Component({
  selector: 'app-protected-image',
  templateUrl: './protected-image.html',
  styleUrl: './protected-image.scss',
})
export class ProtectedImage {
  private readonly media = inject(Media);

  readonly contentId = input.required<string>();
  readonly variant = input<MediaVariant>('thumb');
  readonly order = input(1);
  readonly alt = input('');
  readonly width = input<number | undefined>(undefined);
  readonly height = input<number | undefined>(undefined);
  readonly dominantColor = input('#242b36');
  /** 'contain' fills the parent's height and shows the whole image. */
  readonly fit = input<'cover' | 'contain'>('cover');

  protected readonly src = signal<string | null>(null);
  protected readonly failed = signal(false);
  protected readonly aspectRatio = computed(() => {
    const width = this.width();
    const height = this.height();
    if (width && height) {
      return `${width} / ${height}`;
    }
    return '4 / 3';
  });

  constructor() {
    effect((onCleanup) => {
      const id = this.contentId();
      const variant = this.variant();
      const order = this.order();
      let cancelled = false;
      this.failed.set(false);
      this.src.set(null);
      // Untracked: a Catalog update must not blank images that are already shown.
      void untracked(() => this.media.objectUrl(id, variant, order))
        .then((url) => {
          if (!cancelled) {
            this.src.set(url);
          }
        })
        .catch(() => {
          if (!cancelled) {
            this.failed.set(true);
          }
        });
      onCleanup(() => {
        cancelled = true;
      });
    });
  }
}
