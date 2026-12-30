import { Component, effect, inject, input, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { readApiError } from '../../core/api';
import { Library } from '../../core/library';
import { ArticleDetail } from '../../core/models';
import { InteractionPanel } from '../../shared/interaction-panel/interaction-panel';
import { MarkdownView } from '../../shared/markdown-view/markdown-view';
import { PageStatus } from '../../shared/page-status/page-status';
import { AutoScroll } from './auto-scroll/auto-scroll';

@Component({
  selector: 'app-article-reader',
  imports: [RouterLink, InteractionPanel, MarkdownView, PageStatus, AutoScroll],
  templateUrl: './article-reader.html',
  styleUrl: './article-reader.scss',
})
export class ArticleReader {
  private readonly library = inject(Library);
  readonly id = input.required<string>();

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly article = signal<ArticleDetail | null>(null);

  constructor() {
    effect(() => {
      this.id();
      // Untracked: a background Catalog update must not reload the open article.
      untracked(() => void this.reload());
    });
  }

  protected async reload(): Promise<void> {
    this.loading.set(true);
    this.error.set(null);
    try {
      this.article.set(await this.library.article(this.id()));
    } catch (error) {
      this.article.set(null);
      this.error.set(readApiError(error, '無法載入文章'));
    } finally {
      this.loading.set(false);
    }
  }
}
