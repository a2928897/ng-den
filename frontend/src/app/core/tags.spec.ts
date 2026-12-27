import { CatalogItem, GalleryCard } from './models';
import { collectTags, filterArticlesByTag, filterImageCardsByTag } from './tags';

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
  it('collects unique trimmed tags in locale order', () => {
    expect(collectTags([item('a', [' 旅遊 ', '生活']), item('b', ['生活', '攝影'])])).toEqual([
      '生活',
      '旅遊',
      '攝影',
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
