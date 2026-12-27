import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { ImageHeading } from '../../shared/image-heading/image-heading';
import { PageStatus } from '../../shared/page-status/page-status';
import { ProtectedImage } from '../../shared/protected-image/protected-image';

@Component({
  selector: 'app-home',
  imports: [RouterLink, ImageHeading, PageStatus, ProtectedImage],
  templateUrl: './home.html',
  styleUrl: './home.scss',
})
export class Home {
  protected readonly catalog = inject(Catalog);
  protected readonly recentArticles = computed(() => this.catalog.articles().slice(0, 3));
  protected readonly recentImages = computed(() => this.catalog.imageCards().slice(0, 6));
  protected readonly showHome = computed(
    () =>
      !this.catalog.error() &&
      (this.catalog.imagesLoaded() || this.catalog.articlesLoaded() || this.catalog.loaded()),
  );

  constructor() {
    if (!this.catalog.loaded() && !this.catalog.loading()) {
      void this.catalog.load();
    }
  }

  protected formatDay(value: string): string {
    return formatTaipeiDay(value);
  }
}

function formatTaipeiDay(value: string): string {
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
