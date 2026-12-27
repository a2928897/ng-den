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
    fixture.componentRef.setInput('tags', [
      { name: '生活', count: 4 },
      { name: '旅遊', count: 2 },
    ]);
    fixture.componentRef.setInput('selected', '旅遊');
    fixture.componentRef.setInput('resultCount', 2);
    fixture.componentRef.setInput('listPath', '/gallery');
    await fixture.whenStable();
  });

  it('shows the selected tag count and available tags after opening', async () => {
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('標籤「旅遊」· 共 2 筆');

    const button = fixture.nativeElement.querySelector('button.filter-toggle') as HTMLButtonElement;
    expect(button.closest('.title-row')).toBeTruthy();
    button.click();
    fixture.detectChanges();
    await fixture.whenStable();

    const opened = fixture.nativeElement.textContent as string;
    expect(opened).toContain('搜尋標籤');
    expect(opened).toContain('生活');
    expect(opened).toContain('旅遊');
  });

  it('filters tags with a partial query', async () => {
    const button = fixture.nativeElement.querySelector('button.filter-toggle') as HTMLButtonElement;
    button.click();
    fixture.detectChanges();
    await fixture.whenStable();

    const input = fixture.nativeElement.querySelector('input') as HTMLInputElement;
    input.value = '旅';
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    await fixture.whenStable();

    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('旅遊');
    expect(text).not.toContain('生活');
  });
});
