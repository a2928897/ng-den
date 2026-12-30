import { CatalogItem } from './models';
import { findImageGroup, groupCatalogImages } from './image-groups';

function image(partial: Partial<CatalogItem> & Pick<CatalogItem, 'id' | 'title'>): CatalogItem {
  return {
    type: 'image',
    createdAt: '2026-12-25T00:00:00+08:00',
    updatedAt: '2026-12-25T00:00:00+08:00',
    tags: ['life'],
    source: 'meta-muse',
    visibility: 'family',
    ownerMemberId: 'usr_owner',
    ...partial,
  };
}

describe('groupCatalogImages', () => {
  it('collapses separately archived images that share date, owner, visibility, and group.slug', () => {
    const items = [
      image({
        id: 'img_3',
        title: '角色三與角色四每日圖文 2026-12-25（三）',
        group: { slug: 'character-3-character-4-2026-12-25', order: 3, total: 5 },
      }),
      image({
        id: 'img_1',
        title: '角色三與角色四每日圖文 2026-12-25（一）',
        group: { slug: 'character-3-character-4-2026-12-25', order: 1, total: 5 },
      }),
      image({
        id: 'img_2',
        title: '角色三與角色四每日圖文 2026-12-25（二）',
        group: { slug: 'character-3-character-4-2026-12-25', order: 2, total: 5 },
      }),
    ];

    const cards = groupCatalogImages(items);
    expect(cards.length).toBe(1);
    expect(cards[0].cover.id).toBe('img_1');
    expect(cards[0].count).toBe(3);
    expect(cards[0].members.map((member) => member.id)).toEqual(['img_1', 'img_2', 'img_3']);
  });

  it('keeps a single image as one card', () => {
    const cards = groupCatalogImages([image({ id: 'img_solo', title: '角色五與角色六一起追劇' })]);
    expect(cards.length).toBe(1);
    expect(cards[0].count).toBe(1);
    expect(cards[0].cover.id).toBe('img_solo');
  });

  it('does not merge the same slug across owners or visibility', () => {
    const cards = groupCatalogImages([
      image({
        id: 'img_family',
        title: 'family',
        group: { slug: 'shared-slug', order: 1, total: 2 },
      }),
      image({
        id: 'img_private',
        title: 'private',
        visibility: 'private',
        ownerMemberId: 'usr_member',
        group: { slug: 'shared-slug', order: 1, total: 2 },
      }),
    ]);
    expect(cards.map((card) => card.cover.id).sort()).toEqual(['img_family', 'img_private']);
  });

  it('treats a merged archive post as one card using imageCount', () => {
    const cards = groupCatalogImages([
      image({
        id: 'img_post',
        title: '組圖貼文',
        imageCount: 5,
        groupSlug: 'character-3-character-4-2026-12-25',
        group: { slug: 'character-3-character-4-2026-12-25', order: 1, total: 5 },
      }),
    ]);
    expect(cards.length).toBe(1);
    expect(cards[0].count).toBe(5);
  });

  it('finds the group for a non-cover image id', () => {
    const items = [
      image({
        id: 'img_1',
        title: 'cover',
        group: { slug: 'character-3-character-4-2026-12-25', order: 1, total: 2 },
      }),
      image({
        id: 'img_2',
        title: 'second',
        group: { slug: 'character-3-character-4-2026-12-25', order: 2, total: 2 },
      }),
    ];
    expect(findImageGroup(items, 'img_2')?.cover.id).toBe('img_1');
  });
});
