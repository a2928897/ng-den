import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ImageHeading } from './image-heading';

describe('ImageHeading', () => {
  let fixture: ComponentFixture<ImageHeading>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ImageHeading],
    }).compileComponents();

    fixture = TestBed.createComponent(ImageHeading);
    fixture.componentRef.setInput(
      'title',
      '角色一每日圖文 2026-12-12（二）黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信',
    );
    fixture.componentRef.setInput('caption', '黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信標仍亮著微光');
    fixture.componentRef.setInput('createdAt', '2026-12-12T00:00:00+08:00');
    fixture.componentRef.setInput('rank', 'h1');
    await fixture.whenStable();
  });

  it('shows the short title and the upload date, not the caption prefix', () => {
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('角色一每日圖文（二）');
    expect(text).toContain('2026/12/12');
    expect(text).not.toContain('黃區的風');
    expect(text).not.toContain('淨化塔');
  });
});
