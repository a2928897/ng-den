import { provideHttpClient } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ProtectedImage } from './protected-image';

describe('ProtectedImage', () => {
  let component: ProtectedImage;
  let fixture: ComponentFixture<ProtectedImage>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ProtectedImage],
      providers: [provideHttpClient()],
    }).compileComponents();

    fixture = TestBed.createComponent(ProtectedImage);
    fixture.componentRef.setInput('contentId', 'img_01TESTTESTTESTTESTTESTTEST');
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});
