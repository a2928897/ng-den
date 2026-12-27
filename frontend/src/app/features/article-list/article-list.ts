import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { filterArticlesByTag, normalizeTag, tagOptionsFromItems } from '../../core/tags';
import { PageStatus } from '../../shared/page-status/page-status';
import { TagFilter } from '../../shared/tag-filter/tag-filter';

@Component({
  selector: 'app-article-list',
  imports: [RouterLink, PageStatus, TagFilter],
  templateUrl: './article-list.html',
  styleUrl: './article-list.scss',
})
export class ArticleList {
  protected readonly catalog = inject(Catalog);
  readonly tag = input('');

  protected readonly selectedTag = computed(() => normalizeTag(this.tag()));
  protected readonly availableTags = computed(() =>
    tagOptionsFromItems(this.catalog.articles(), this.catalog.tagStats()),
  );
  protected readonly visibleArticles = computed(() =>
    filterArticlesByTag(this.catalog.articles(), this.selectedTag()),
  );

  constructor() {
    if (!this.catalog.loaded() && !this.catalog.loading()) {
      void this.catalog.load();
    }
  }

  protected formatDay(value: string): string {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return value;
    }
    return new Intl.DateTimeFormat('zh-TW', {
      timeZone: 'Asia/Taipei',
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
    }).format(date);
  }
}
