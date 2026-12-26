import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { ImageHeading } from '../../shared/image-heading/image-heading';
import { PageStatus } from '../../shared/page-status/page-status';
import { ProtectedImage } from '../../shared/protected-image/protected-image';

@Component({
  selector: 'app-gallery',
  imports: [RouterLink, ImageHeading, PageStatus, ProtectedImage],
  templateUrl: './gallery.html',
  styleUrl: './gallery.scss',
})
export class Gallery {
  protected readonly catalog = inject(Catalog);

  constructor() {
    if (!this.catalog.loaded() && !this.catalog.loading()) {
      void this.catalog.load();
    }
  }
}
