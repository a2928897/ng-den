import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { ContentKind } from '../../core/models';
import { cardTagOptions, tagOptionsFromItems } from '../../core/tags';
import { PageStatus } from '../../shared/page-status/page-status';

@Component({
  selector: 'app-admin',
  imports: [RouterLink, PageStatus],
  templateUrl: './admin.html',
  styleUrl: './admin.scss',
})
export class Admin {
  protected readonly catalog = inject(Catalog);
  protected readonly kinds: ReadonlyArray<{ kind: ContentKind; label: string }> = [
    { kind: 'article', label: '文章標籤' },
    { kind: 'image', label: '圖片標籤' },
  ];
  protected readonly selected = signal<ContentKind | null>(null);
  protected readonly selectedLabel = computed(
    () => this.kinds.find((entry) => entry.kind === this.selected())?.label ?? '',
  );
  protected readonly ready = computed(() =>
    this.selected() === 'image' ? this.catalog.imagesLoaded() : this.catalog.articlesLoaded(),
  );
  /** Counted from the loaded Catalog, most used first. A group of images counts once. */
  protected readonly tags = computed(() => {
    switch (this.selected()) {
      case 'article':
        return tagOptionsFromItems(this.catalog.articles());
      case 'image':
        return cardTagOptions(this.catalog.imageCards());
      default:
        return [];
    }
  });

  protected select(kind: ContentKind): void {
    this.selected.update((current) => (current === kind ? null : kind));
  }
}
