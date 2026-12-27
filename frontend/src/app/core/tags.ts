import { CatalogItem, GalleryCard, TagCount, TagOption } from './models';

export const TAG_FILTER_PAGE_SIZE = 30;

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
  return tagOptionsFromItems(items).map((option) => option.name);
}

export function tagOptionsFromItems(items: CatalogItem[], stats?: Record<string, TagCount>): TagOption[] {
  const local = localTagCounts(items);
  return sortTagOptions(
    [...local.entries()].map(([name, count]) => ({
      name,
      count: stats?.[name]?.total ?? count,
    })),
  );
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
  return cardTagOptions(cards).map((option) => option.name);
}

export function cardTagOptions(cards: GalleryCard[], stats?: Record<string, TagCount>): TagOption[] {
  const local = new Map<string, number>();
  for (const card of cards) {
    const seen = new Set<string>();
    for (const member of card.members) {
      for (const raw of member.tags ?? []) {
        const tag = normalizeTag(raw);
        if (tag) {
          seen.add(tag);
        }
      }
    }
    for (const tag of seen) {
      local.set(tag, (local.get(tag) ?? 0) + 1);
    }
  }
  return [...local.entries()]
    .map(([name, count]) => ({
      name,
      count: stats?.[name]?.total ?? count,
    }))
    .sort((left, right) => right.count - left.count || left.name.localeCompare(right.name, 'zh-Hant'));
}

export function tagMatchesQuery(tag: string, query: string): boolean {
  const needle = normalizeTag(query).toLocaleLowerCase('zh-Hant');
  if (!needle) {
    return true;
  }
  return normalizeTag(tag).toLocaleLowerCase('zh-Hant').includes(needle);
}

export function visibleTagOptions(
  tags: TagOption[],
  query: string,
  expanded: boolean,
  selected = '',
  pageSize = TAG_FILTER_PAGE_SIZE,
): TagOption[] {
  const matched = tags.filter((tag) => tagMatchesQuery(tag.name, query));
  if (expanded || matched.length <= pageSize) {
    return matched;
  }
  const shown = matched.slice(0, pageSize);
  const selectedName = normalizeTag(selected);
  if (selectedName && !shown.some((tag) => tag.name === selectedName)) {
    const selectedTag = matched.find((tag) => tag.name === selectedName);
    if (selectedTag) {
      return [...shown, selectedTag];
    }
  }
  return shown;
}

export function mergeTagStats(
  left: Record<string, TagCount> | undefined,
  right: Record<string, TagCount> | undefined,
): Record<string, TagCount> {
  const merged: Record<string, TagCount> = {};
  for (const source of [left, right]) {
    if (!source) {
      continue;
    }
    for (const [name, count] of Object.entries(source)) {
      const tag = normalizeTag(name);
      if (!tag) {
        continue;
      }
      const current = merged[tag] ?? { articles: 0, images: 0, total: 0 };
      merged[tag] = {
        articles: current.articles + (count.articles || 0),
        images: current.images + (count.images || 0),
        total: current.total + (count.total || 0),
      };
    }
  }
  return merged;
}

function localTagCounts(items: CatalogItem[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const item of items) {
    const seen = new Set<string>();
    for (const raw of item.tags ?? []) {
      const tag = normalizeTag(raw);
      if (!tag || seen.has(tag)) {
        continue;
      }
      seen.add(tag);
      counts.set(tag, (counts.get(tag) ?? 0) + 1);
    }
  }
  return counts;
}

function sortTagOptions(options: TagOption[]): TagOption[] {
  return [...options].sort(
    (left, right) => right.count - left.count || left.name.localeCompare(right.name, 'zh-Hant'),
  );
}
