import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { readApiError } from '../../core/api';
import { Layout } from '../../core/layout';
import { Library } from '../../core/library';
import { ImageDetail as ImageDetailModel } from '../../core/models';
import { InteractionPanel } from '../../shared/interaction-panel/interaction-panel';
import { MarkdownView } from '../../shared/markdown-view/markdown-view';
import { PageStatus } from '../../shared/page-status/page-status';
import { ProtectedImage } from '../../shared/protected-image/protected-image';

@Component({
  selector: 'app-image-detail',
  imports: [RouterLink, InteractionPanel, MarkdownView, PageStatus, ProtectedImage],
  templateUrl: './image-detail.html',
  styleUrl: './image-detail.scss',
})
export class ImageDetail {
  private readonly library = inject(Library);
  protected readonly layout = inject(Layout);
  readonly id = input.required<string>();

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly image = signal<ImageDetailModel | null>(null);
  protected readonly order = signal(1);

  protected readonly imageCount = computed(() => this.image()?.catalog.imageCount || 1);
  protected readonly description = computed(() => {
    const meta = this.image()?.meta ?? {};
    const value = meta['description'];
    return typeof value === 'string' ? value : '';
  });
  protected readonly caption = computed(() => {
    const meta = this.image()?.meta ?? {};
    const value = meta['caption'] ?? this.image()?.catalog.caption;
    return typeof value === 'string' ? value : '';
  });
  protected readonly alt = computed(() => {
    const meta = this.image()?.meta ?? {};
    const value = meta['alt'] ?? this.image()?.catalog.alt ?? this.image()?.catalog.title;
    return typeof value === 'string' ? value : '';
  });

  constructor() {
    effect(() => {
      this.id();
      this.order.set(1);
      void this.reload();
    });
  }

  protected async reload(): Promise<void> {
    this.loading.set(true);
    this.error.set(null);
    try {
      this.image.set(await this.library.image(this.id()));
    } catch (error) {
      this.image.set(null);
      this.error.set(readApiError(error, '無法載入圖片'));
    } finally {
      this.loading.set(false);
    }
  }

  protected previous(): void {
    this.order.update((value) => Math.max(1, value - 1));
  }

  protected next(): void {
    this.order.update((value) => Math.min(this.imageCount(), value + 1));
  }
}
