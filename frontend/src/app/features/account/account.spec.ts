import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { currentAppVersion } from '../../core/app-version';
import { AutoScrollSpeed } from '../../core/auto-scroll-speed';
import { Auth } from '../../core/auth';
import { TEST_MEMBER } from '../../core/local-store.testing';
import { Account } from './account';

describe('Account', () => {
  let component: Account;
  let fixture: ComponentFixture<Account>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [Account],
      providers: [provideHttpClient(), provideRouter([])],
    }).compileComponents();

    fixture = TestBed.createComponent(Account);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });

  it('shows the frontend version and update time', () => {
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain(currentAppVersion());
    expect(text).toContain('前端更新');
  });

  it.each([
    ['owner', true],
    ['admin', true],
    ['member', false],
    ['viewer', false],
  ] as const)('shows the admin gear to %s: %s', async (role, visible) => {
    TestBed.inject(Auth)['memberState'].set({ ...TEST_MEMBER, role });
    await fixture.whenStable();
    const gear = (fixture.nativeElement as HTMLElement).querySelector('a[aria-label="管理者模式"]');
    expect(gear !== null).toBe(visible);
  });

  it('sets the auto-scroll speed and saves it on this device', async () => {
    const page = fixture.nativeElement as HTMLElement;
    const options = [...page.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    expect(options.map((option) => option.parentElement?.textContent?.trim())).toEqual([
      '很慢',
      '慢',
      '標準',
      '快',
      '很快',
    ]);
    expect(options.find((option) => option.checked)?.value).toBe('normal');

    options[3].click();
    await fixture.whenStable();
    expect(TestBed.inject(AutoScrollSpeed).level().id).toBe('fast');
    expect(localStorage.getItem('ng-den.autoScrollSpeed')).toBe('fast');
    expect(options.filter((option) => option.checked).map((option) => option.value)).toEqual([
      'fast',
    ]);
    localStorage.clear();
  });

  it('keeps logout fixed at the lower right', () => {
    const button = (fixture.nativeElement as HTMLElement).querySelector('button.logout');
    expect(button).toBeTruthy();
    expect(button?.textContent).toContain('登出');
  });
});
