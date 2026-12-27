import { CatalogItem, GalleryCard } from './models';

export function normalizeTag(value: string | null | undefined): string {
  return typeof value === 'string' ? value.trim() : '';
}

export function itemHasTag(item: CatalogItem, tag: string): boolean {
  const selected = normalizeTag(tag);
  if (!selected) {
    return true;
  }
  return (item.tags ?? []).some((entry) => normalizeTag(entry) === selected);
}

export function collectTags(items: CatalogItem[]): string[] {
  const tags = new Set<string>();
  for (const item of items) {
    for (const tag of item.tags ?? []) {
      const normalized = normalizeTag(tag);
      if (normalized) {
        tags.add(normalized);
      }
    }
  }
  return [...tags].sort((left, right) => left.localeCompare(right, 'zh-Hant'));
}

export function filterArticlesByTag(items: CatalogItem[], tag: string): CatalogItem[] {
  const selected = normalizeTag(tag);
  if (!selected) {
    return items;
  }
  return items.filter((item) => itemHasTag(item, selected));
}

export function filterImageCardsByTag(cards: GalleryCard[], tag: string): GalleryCard[] {
  const selected = normalizeTag(tag);
  if (!selected) {
    return cards;
  }
  return cards.filter((card) => card.members.some((member) => itemHasTag(member, selected)));
}

export function collectCardTags(cards: GalleryCard[]): string[] {
  return collectTags(cards.flatMap((card) => card.members));
}
