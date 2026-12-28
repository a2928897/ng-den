import { signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { Catalog } from '../../core/catalog';
import { groupCatalogImages } from '../../core/image-groups';
import { testItem } from '../../core/local-store.testing';
import { CatalogItem } from '../../core/models';
import { Admin } from './admin';

const DAY = '2026-12-28T00:00:00+08:00';

function tagged(id: string, type: 'article' | 'image', tags: string[]): CatalogItem {
  return { ...testItem(id, type, DAY), tags };
}

describe('Admin', () => {
  let fixture: ComponentFixture<Admin>;
  let page: HTMLElement;

  beforeEach(async () => {
    const articles = [
      tagged('art_1', 'article', ['Angular', '雲端']),
      tagged('art_2', 'article', ['雲端']),
      ...Array.from({ length: 40 }, (_, index) =>
        tagged(`art_more_${index}`, 'article', [`主題${index}`, '雲端']),
      ),
    ];
    const images = [tagged('img_1', 'image', ['庭院', '海邊']), tagged('img_2', 'image', ['海邊'])];
    await TestBed.configureTestingModule({
      imports: [Admin],
      providers: [
        provideRouter([]),
        {
          provide: Catalog,
          useValue: {
            articles: signal(articles),
            imageCards: signal(groupCatalogImages(images)),
            articlesLoaded: signal(true),
            imagesLoaded: signal(true),
            error: signal(null),
          },
        },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(Admin);
    page = fixture.nativeElement;
    await fixture.whenStable();
  });

  const press = async (label: string) => {
    [...page.querySelectorAll('button')].find((button) => button.textContent?.includes(label))?.click();
    await fixture.whenStable();
  };
  const listed = () =>
    [...page.querySelectorAll('li')].map((entry) => entry.textContent?.replace(/\s+/g, ' ').trim());

  it('lists nothing until a kind is chosen', () => {
    expect(page.textContent).toContain('標籤統計');
    expect(listed()).toEqual([]);
  });

  it('lists every article tag, most used first', async () => {
    await press('文章標籤');
    expect(listed()).toHaveLength(42);
    expect(listed()[0]).toBe('雲端 (42)');
    expect(page.querySelector('li .count')?.textContent).toBe('(42)');
  });

  it('switches to image tags and closes on a second press', async () => {
    await press('文章標籤');
    await press('圖片標籤');
    expect(listed()).toEqual(['海邊 (2)', '庭院 (1)']);
    await press('圖片標籤');
    expect(listed()).toEqual([]);
  });
});
