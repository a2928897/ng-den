import { CatalogItem, GalleryCard } from './models';

export function groupSlugOf(item: CatalogItem): string | undefined {
  const nested = item.group?.slug;
  if (typeof nested === 'string' && nested.trim().length > 0) {
    return nested.trim();
  }
  if (typeof item.groupSlug === 'string' && item.groupSlug.trim().length > 0) {
    return item.groupSlug.trim();
  }
  return undefined;
}

export function groupOrderOf(item: CatalogItem): number {
  const order = item.group?.order;
  return typeof order === 'number' && Number.isFinite(order) && order > 0 ? order : 1;
}

export function taipeiDateKey(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value.slice(0, 10);
  }
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Taipei',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date);
}

export function groupKeyOf(item: CatalogItem): string {
  const slug = groupSlugOf(item);
  if (!slug) {
    return `id:${item.id}`;
  }
  const visibility = item.visibility || 'private';
  const owner = item.ownerMemberId || '';
  return `${taipeiDateKey(item.createdAt)}|${owner}|${visibility}|${slug}`;
}

export function groupCatalogImages(items: CatalogItem[]): GalleryCard[] {
  const buckets = new Map<string, CatalogItem[]>();
  const keys: string[] = [];
  for (const item of items) {
    const key = groupKeyOf(item);
    const bucket = buckets.get(key);
    if (bucket) {
      bucket.push(item);
    } else {
      buckets.set(key, [item]);
      keys.push(key);
    }
  }

  const cards = keys.map((key) => {
    const members = [...(buckets.get(key) ?? [])].sort(compareGroupMembers);
    const cover = members[0];
    const mergedCount = members.length === 1 && (cover.imageCount || 1) > 1 ? cover.imageCount || 1 : members.length;
    return { cover, members, count: mergedCount } satisfies GalleryCard;
  });

  return cards.sort((left, right) => right.cover.createdAt.localeCompare(left.cover.createdAt));
}

export function findImageGroup(items: CatalogItem[], id: string): GalleryCard | undefined {
  return groupCatalogImages(items).find((card) => card.members.some((member) => member.id === id));
}

function compareGroupMembers(left: CatalogItem, right: CatalogItem): number {
  const byOrder = groupOrderOf(left) - groupOrderOf(right);
  if (byOrder !== 0) {
    return byOrder;
  }
  return left.id.localeCompare(right.id);
}
