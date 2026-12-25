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
