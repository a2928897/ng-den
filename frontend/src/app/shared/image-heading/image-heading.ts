import { Component, computed, input } from '@angular/core';
import { formatImageUploadDate, shortImageTitle } from '../../core/image-title';

@Component({
  selector: 'app-image-heading',
  templateUrl: './image-heading.html',
  styleUrl: './image-heading.scss',
})
export class ImageHeading {
  readonly title = input.required<string>();
  readonly caption = input('');
  readonly createdAt = input.required<string>();
  readonly rank = input<'h1' | 'strong'>('strong');

  protected readonly shortTitle = computed(() => shortImageTitle(this.title(), this.caption()));
  protected readonly uploadDate = computed(() => formatImageUploadDate(this.createdAt()));
}
