import { Component, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-tag-filter',
  imports: [RouterLink],
  templateUrl: './tag-filter.html',
  styleUrl: './tag-filter.scss',
})
export class TagFilter {
  readonly tags = input.required<string[]>();
  readonly selected = input('');
  readonly resultCount = input<number | null>(null);
  readonly listPath = input.required<string>();
  protected readonly open = signal(false);

  protected toggle(): void {
    this.open.update((value) => !value);
  }

  protected close(): void {
    this.open.set(false);
  }
}
