import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ImageDetail } from './image-detail';

describe('ImageDetail', () => {
  let component: ImageDetail;
  let fixture: ComponentFixture<ImageDetail>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ImageDetail],
      providers: [provideHttpClient(), provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(ImageDetail);
    fixture.componentRef.setInput('id', 'img_01TESTTESTTESTTESTTESTTEST');
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});
