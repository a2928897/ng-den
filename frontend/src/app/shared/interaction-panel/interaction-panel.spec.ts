import { provideHttpClient } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { InteractionPanel } from './interaction-panel';

describe('InteractionPanel', () => {
  let component: InteractionPanel;
  let fixture: ComponentFixture<InteractionPanel>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [InteractionPanel],
      providers: [provideHttpClient()],
    }).compileComponents();

    fixture = TestBed.createComponent(InteractionPanel);
    fixture.componentRef.setInput('targetType', 'image');
    fixture.componentRef.setInput('targetId', 'img_01TESTTESTTESTTESTTESTTEST');
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});
