import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { Login } from './login';

describe('Login', () => {
  let component: Login;
  let fixture: ComponentFixture<Login>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [Login],
      providers: [provideHttpClient(), provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(Login);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('shows the house logo above the login form', () => {
    const image = fixture.nativeElement.querySelector('.auth-logo') as HTMLImageElement | null;
    const form = fixture.nativeElement.querySelector('form');
    expect(image).toBeTruthy();
    expect(image?.getAttribute('ngSrc') ?? image?.getAttribute('src')).toContain('ng-den-logo.jpg');
    expect(image && form && image.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(image && getComputedStyle(image).borderRadius).toBe('22%');
  });

  it('shows the product slogan and omits the old login heading', () => {
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('ng-den 您的數位內容小窩');
    expect(text).not.toContain('登入 ng-den');
    expect(text).not.toContain('你的數位內容小窩');
  });
});
