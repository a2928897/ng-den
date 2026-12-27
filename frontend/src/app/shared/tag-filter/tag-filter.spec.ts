import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { TagFilter } from './tag-filter';

describe('TagFilter', () => {
  let fixture: ComponentFixture<TagFilter>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [TagFilter],
      providers: [provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(TagFilter);
    fixture.componentRef.setInput('tags', ['生活', '旅遊']);
    fixture.componentRef.setInput('selected', '旅遊');
    fixture.componentRef.setInput('resultCount', 2);
    fixture.componentRef.setInput('listPath', '/gallery');
    await fixture.whenStable();
  });

  it('shows the selected tag count and available tags after opening', async () => {
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('標籤「旅遊」· 共 2 筆');

    const button = fixture.nativeElement.querySelector('button') as HTMLButtonElement;
    button.click();
    fixture.detectChanges();
    await fixture.whenStable();

    const opened = fixture.nativeElement.textContent as string;
    expect(opened).toContain('生活');
    expect(opened).toContain('旅遊');
  });
});
