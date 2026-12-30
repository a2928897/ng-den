import { provideHttpClientTesting } from '@angular/common/http/testing';
import { By } from '@angular/platform-browser';
import { vi } from 'vitest';
import { Library } from '../../core/library';
import { testItem } from '../../core/local-store.testing';
import { AutoScroll } from './auto-scroll/auto-scroll';
import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ArticleReader } from './article-reader';

describe('ArticleReader', () => {
  let component: ArticleReader;
  let fixture: ComponentFixture<ArticleReader>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ArticleReader],
      providers: [provideHttpClient(), provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(ArticleReader);
    fixture.componentRef.setInput('id', 'art_01TESTTESTTESTTESTTESTTEST');
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});

describe('ArticleReader auto-scroll', () => {
  const article = vi.fn();

  async function open(): Promise<ComponentFixture<ArticleReader>> {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([]),
        { provide: Library, useValue: { article } },
      ],
    });
    const fixture = TestBed.createComponent(ArticleReader);
    fixture.componentRef.setInput('id', 'art_1');
    await fixture.whenStable();
    await vi.waitFor(() => expect(fixture.componentInstance['loading']()).toBe(false));
    await fixture.whenStable();
    return fixture;
  }

  const detail = (id: string) => ({
    catalog: testItem(id, 'article', '2026-12-30T00:00:00+08:00'),
    meta: {},
    markdown: '內文',
  });

  it('adds the control outside the article and leaves room below the content', async () => {
    article.mockImplementation(async (id: string) => detail(id));
    const fixture = await open();
    const page: HTMLElement = fixture.nativeElement.querySelector('article');
    const control = fixture.debugElement.query(By.directive(AutoScroll));
    expect(control.componentInstance.content()).toBe(page);
    expect(page.contains(control.nativeElement)).toBe(false);
    expect(page.classList).toContain('with-auto-scroll');
    expect(fixture.nativeElement.querySelector('input, select')).toBeNull();
  });

  it('removes the control while another article loads', async () => {
    article.mockImplementation(async (id: string) => detail(id));
    const fixture = await open();
    article.mockImplementation(() => new Promise(() => undefined));
    fixture.componentRef.setInput('id', 'art_2');
    await fixture.whenStable();
    expect(fixture.nativeElement.querySelector('app-auto-scroll')).toBeNull();
  });

  it('offers no control when the article fails to load', async () => {
    article.mockImplementation(async () => {
      throw new Error('offline');
    });
    const fixture = await open();
    expect(fixture.nativeElement.querySelector('app-auto-scroll')).toBeNull();
  });
});
