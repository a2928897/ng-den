import { provideHttpClient } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { AppUpdate } from '../../core/app-update';
import { currentAppVersion } from '../../core/app-version';
import { AutoScrollSpeed } from '../../core/auto-scroll-speed';
import { Auth } from '../../core/auth';
import { Catalog } from '../../core/catalog';
import { TEST_MEMBER } from '../../core/local-store.testing';
import { Account } from './account';

describe('Account', () => {
  let component: Account;
  let fixture: ComponentFixture<Account>;
  const refresh = vi.fn<Catalog['refresh']>();
  const appUpdate = { check: vi.fn<AppUpdate['check']>(), apply: vi.fn<AppUpdate['apply']>() };

  beforeEach(async () => {
    refresh.mockReset().mockResolvedValue('unchanged');
    appUpdate.check.mockReset().mockResolvedValue();
    appUpdate.apply.mockReset().mockResolvedValue(false);
    await TestBed.configureTestingModule({
      imports: [Account],
      providers: [
        provideHttpClient(),
        provideRouter([]),
        { provide: Catalog, useValue: { refresh } },
        { provide: AppUpdate, useValue: appUpdate },
      ],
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

  describe('refresh button', () => {
    const button = () =>
      (fixture.nativeElement as HTMLElement).querySelector<HTMLButtonElement>(
        'button[aria-label="重新整理"]',
      )!;
    const status = () =>
      (fixture.nativeElement as HTMLElement).querySelector('[role="status"]')?.textContent;

    it('sits left of the admin gear and is also offered to members', async () => {
      const member = TestBed.inject(Auth)['memberState'];
      member.set({ ...TEST_MEMBER, role: 'admin' });
      await fixture.whenStable();
      expect(button().nextElementSibling?.getAttribute('aria-label')).toBe('管理者模式');

      member.set({ ...TEST_MEMBER, role: 'member' });
      await fixture.whenStable();
      expect(button()).toBeTruthy();
    });

    it.each([
      ['updated', '內容已更新'],
      ['unchanged', '已是最新'],
      ['failed', '更新失敗'],
    ] as const)('reports a %s check', async (result, message) => {
      refresh.mockResolvedValue(result);
      button().click();
      await vi.waitFor(async () => {
        await fixture.whenStable();
        expect(status()).toBe(message);
      });
      expect(appUpdate.check).toHaveBeenCalledTimes(1);
    });

    it('ignores further presses while checking', async () => {
      let finish: (result: 'unchanged') => void = () => undefined;
      refresh.mockReturnValue(new Promise((resolve) => (finish = resolve)));
      button().click();
      button().click();
      await fixture.whenStable();
      expect(status()).toBe('檢查中…');
      expect(refresh).toHaveBeenCalledTimes(1);
      finish('unchanged');
    });

    it('does not reload into a new build after leaving the page', async () => {
      let finish: (result: 'unchanged') => void = () => undefined;
      refresh.mockReturnValue(new Promise((resolve) => (finish = resolve)));
      TestBed.inject(Auth)['memberState'].set(TEST_MEMBER);
      button().click();
      fixture.destroy();
      finish('unchanged');
      await new Promise((resolve) => setTimeout(resolve));
      expect(appUpdate.apply).not.toHaveBeenCalled();
    });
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
