import { ComponentFixture, TestBed } from '@angular/core/testing';
import { BootSplash } from './boot-splash';

describe('BootSplash', () => {
  let component: BootSplash;
  let fixture: ComponentFixture<BootSplash>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [BootSplash],
    }).compileComponents();

    fixture = TestBed.createComponent(BootSplash);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('shows the house logo on a black splash', () => {
    const image = fixture.nativeElement.querySelector('img') as HTMLImageElement | null;
    expect(image?.getAttribute('ngSrc') ?? image?.getAttribute('src')).toContain('ng-den-logo.jpg');
    expect(image && getComputedStyle(image).borderRadius).toBe('22%');
  });
});
