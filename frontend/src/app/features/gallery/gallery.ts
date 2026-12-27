import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { cardTagOptions, filterImageCardsByTag, normalizeTag } from '../../core/tags';
import { ImageHeading } from '../../shared/image-heading/image-heading';
import { PageStatus } from '../../shared/page-status/page-status';
import { ProtectedImage } from '../../shared/protected-image/protected-image';
import { TagFilter } from '../../shared/tag-filter/tag-filter';

@Component({
  selector: 'app-gallery',
  imports: [RouterLink, ImageHeading, PageStatus, ProtectedImage, TagFilter],
  templateUrl: './gallery.html',
  styleUrl: './gallery.scss',
})
export class Gallery {
  protected readonly catalog = inject(Catalog);
  readonly tag = input('');

  protected readonly selectedTag = computed(() => normalizeTag(this.tag()));
  protected readonly availableTags = computed(() =>
    cardTagOptions(this.catalog.imageCards(), this.catalog.tagStats()),
  );
  protected readonly visibleCards = computed(() =>
    filterImageCardsByTag(this.catalog.imageCards(), this.selectedTag()),
  );

  constructor() {
    if (!this.catalog.loaded() && !this.catalog.loading()) {
      void this.catalog.load();
    }
  }
}
