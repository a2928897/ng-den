import { CatalogItem, GalleryCard } from './models';
import {
  collectTags,
  filterArticlesByTag,
  filterImageCardsByTag,
  tagMatchesQuery,
  tagOptionsFromItems,
  visibleTagOptions,
} from './tags';

function item(id: string, tags: string[]): CatalogItem {
  return {
    id,
    type: 'article',
    title: id,
    createdAt: '2026-12-27T00:00:00+08:00',
    updatedAt: '2026-12-27T00:00:00+08:00',
    tags,
    source: 'grok',
  };
}

describe('tags', () => {
  it('collects unique trimmed tags by usage count', () => {
    expect(collectTags([item('a', [' 旅遊 ', '生活']), item('b', ['生活', '攝影'])])).toEqual([
      '生活',
      '旅遊',
      '攝影',
    ]);
  });

  it('ranks tags by persisted global counts when present', () => {
    const options = tagOptionsFromItems(
      [item('a', ['旅遊', '生活']), item('b', ['生活'])],
      {
        旅遊: { articles: 1, images: 8, total: 9 },
        生活: { articles: 2, images: 1, total: 3 },
      },
    );
    expect(options.map((entry) => entry.name)).toEqual(['旅遊', '生活']);
  });

  it('matches a partial tag query', () => {
    expect(tagMatchesQuery('GitHub Copilot', 'copilot')).toBe(true);
    expect(tagMatchesQuery('生活', '旅')).toBe(false);
  });

  it('shows at most 30 tags until expanded', () => {
    const tags = Array.from({ length: 32 }, (_, index) => ({
      name: `標籤${index + 1}`,
      count: 32 - index,
    }));
    expect(visibleTagOptions(tags, '', false)).toHaveLength(30);
    expect(visibleTagOptions(tags, '', true)).toHaveLength(32);
    expect(visibleTagOptions(tags, '標籤3', false).map((entry) => entry.name)).toEqual([
      '標籤3',
      '標籤30',
      '標籤31',
      '標籤32',
    ]);
  });

  it('filters articles by an exact tag', () => {
    const articles = [item('a', ['生活']), item('b', ['旅遊'])];
    expect(filterArticlesByTag(articles, '旅遊').map((entry) => entry.id)).toEqual(['b']);
  });

  it('keeps a gallery card when any member has the tag', () => {
    const cover = { ...item('img-1', ['庭院']), type: 'image' as const };
    const member = { ...item('img-2', ['黃昏']), type: 'image' as const };
    const cards: GalleryCard[] = [{ cover, members: [cover, member], count: 2 }];
    expect(filterImageCardsByTag(cards, '黃昏')).toHaveLength(1);
    expect(filterImageCardsByTag(cards, '建築')).toHaveLength(0);
  });
});
