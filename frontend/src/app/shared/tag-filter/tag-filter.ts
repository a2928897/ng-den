import { Component, computed, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TagOption } from '../../core/models';
import { TAG_FILTER_PAGE_SIZE, tagMatchesQuery, visibleTagOptions } from '../../core/tags';

@Component({
  selector: 'app-tag-filter',
  imports: [RouterLink],
  templateUrl: './tag-filter.html',
  styleUrl: './tag-filter.scss',
})
export class TagFilter {
  readonly tags = input.required<TagOption[]>();
  readonly selected = input('');
  readonly resultCount = input<number | null>(null);
  readonly listPath = input.required<string>();
  protected readonly open = signal(false);
  protected readonly query = signal('');
  protected readonly expanded = signal(false);
  protected readonly matchedCount = computed(
    () => this.tags().filter((tag) => tagMatchesQuery(tag.name, this.query())).length,
  );
  protected readonly visibleTags = computed(() =>
    visibleTagOptions(this.tags(), this.query(), this.expanded(), this.selected()),
  );
  protected readonly hiddenCount = computed(() =>
    Math.max(0, this.matchedCount() - Math.min(this.matchedCount(), TAG_FILTER_PAGE_SIZE)),
  );

  protected toggle(): void {
    this.open.update((value) => !value);
    if (!this.open()) {
      this.resetPanel();
    }
  }

  protected close(): void {
    this.open.set(false);
    this.resetPanel();
  }

  protected onQuery(event: Event): void {
    const value = event.target instanceof HTMLInputElement ? event.target.value : '';
    this.query.set(value);
    this.expanded.set(false);
  }

  protected expand(): void {
    this.expanded.set(true);
  }

  protected collapse(): void {
    this.expanded.set(false);
  }

  private resetPanel(): void {
    this.query.set('');
    this.expanded.set(false);
  }
}
