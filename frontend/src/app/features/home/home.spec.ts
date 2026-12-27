import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { Catalog } from '../../core/catalog';
import { CatalogItem, GalleryCard } from '../../core/models';
import { Home } from './home';

function article(id: string, createdAt: string): CatalogItem {
  return {
    id,
    type: 'article',
    title: id,
    createdAt,
    updatedAt: createdAt,
    tags: [],
    source: 'test',
  };
}

function image(id: string, createdAt: string, group?: CatalogItem['group']): CatalogItem {
  return {
    id,
    type: 'image',
    title: id,
    createdAt,
    updatedAt: createdAt,
    tags: [],
    source: 'test',
    width: 800,
    height: 600,
    group,
  };
}

function card(cover: CatalogItem, count = 1): GalleryCard {
  return { cover, members: [cover], count };
}

describe('Home', () => {
  let component: Home;
  let fixture: ComponentFixture<Home>;
  const articles = signal<CatalogItem[]>([]);
  const imageCards = signal<GalleryCard[]>([]);

  beforeEach(async () => {
    articles.set([
      article('art_new', '2026-12-26T12:00:00+08:00'),
      article('art_2', '2026-12-25T12:00:00+08:00'),
      article('art_3', '2026-12-24T12:00:00+08:00'),
      article('art_old', '2026-12-23T12:00:00+08:00'),
      article('art_older', '2026-12-22T12:00:00+08:00'),
    ]);
    imageCards.set([
      card(image('img_group', '2026-12-26T10:00:00+08:00', { slug: 'set-a', order: 1, total: 3 }), 3),
      card(image('img_2', '2026-12-25T10:00:00+08:00')),
      card(image('img_3', '2026-12-24T10:00:00+08:00')),
      card(image('img_4', '2026-12-23T10:00:00+08:00')),
      card(image('img_5', '2026-12-22T10:00:00+08:00')),
      card(image('img_6', '2026-12-21T10:00:00+08:00')),
      card(image('img_old', '2026-12-20T10:00:00+08:00')),
    ]);

    await TestBed.configureTestingModule({
      imports: [Home],
      providers: [
        provideHttpClient(),
        provideRouter([]),
        {
          provide: Catalog,
          useValue: {
            articles: articles.asReadonly(),
            imageCards: imageCards.asReadonly(),
            loaded: signal(true).asReadonly(),
            loading: signal(false).asReadonly(),
            imagesLoaded: signal(true).asReadonly(),
            imagesLoading: signal(false).asReadonly(),
            articlesLoaded: signal(true).asReadonly(),
            articlesLoading: signal(false).asReadonly(),
            error: signal(null).asReadonly(),
            isEmpty: signal(false).asReadonly(),
            load: async () => undefined,
          },
        },
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(Home);
    component = fixture.componentInstance;
    fixture.detectChanges();
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('shows only the newest 3 articles and 6 grouped image cards', () => {
    const articleTitles = [...fixture.nativeElement.querySelectorAll('.article-list strong')].map(
      (node: HTMLElement) => node.textContent,
    );
    const imageTitles = [...fixture.nativeElement.querySelectorAll('.image-grid app-image-heading strong')].map(
      (node: HTMLElement) => node.textContent,
    );
    expect(articleTitles).toEqual(['art_new', 'art_2', 'art_3']);
    expect(imageTitles).toEqual(['img_group', 'img_2', 'img_3', 'img_4', 'img_5', 'img_6']);
    expect(fixture.nativeElement.textContent).toContain('3 張組圖');
    expect(fixture.nativeElement.textContent).not.toContain('art_old');
    expect(fixture.nativeElement.textContent).not.toContain('img_old');
  });
});
