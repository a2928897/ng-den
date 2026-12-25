import { ComponentFixture, TestBed } from '@angular/core/testing';
import { PageStatus } from './page-status';

describe('PageStatus', () => {
  let component: PageStatus;
  let fixture: ComponentFixture<PageStatus>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [PageStatus],
    }).compileComponents();

    fixture = TestBed.createComponent(PageStatus);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});
