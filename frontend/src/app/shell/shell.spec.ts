import { signal } from '@angular/core';
import { provideRouter, Router } from '@angular/router';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { Auth } from '../core/auth';
import { Catalog } from '../core/catalog';
import { Shell } from './shell';

describe('Shell', () => {
  let fixture: ComponentFixture<Shell>;
  const authenticated = signal(true);
  const updateFailed = signal(false);
  const load = vi.fn();

  beforeEach(async () => {
    authenticated.set(true);
    updateFailed.set(false);
    load.mockClear();
    await TestBed.configureTestingModule({
      imports: [Shell],
      providers: [
        provideRouter([{ path: '**', children: [] }]),
        {
          provide: Auth,
          useValue: {
            isAuthenticated: authenticated,
            mustChangePassword: () => false,
            member: () => null,
          },
        },
        { provide: Catalog, useValue: { updateFailed, load } },
      ],
    }).compileComponents();

    fixture = TestBed.createComponent(Shell);
    await fixture.whenStable();
  });

  it('stays on the page while the session is valid', () => {
    expect(TestBed.inject(Router).url).toBe('/');
  });

  it('returns to login when the background check ends the session', async () => {
    authenticated.set(false);
    await fixture.whenStable();
    await vi.waitFor(() => expect(TestBed.inject(Router).url).toBe('/login'));
  });

  it('says when saved content could not be updated and offers a retry', async () => {
    expect(fixture.nativeElement.querySelector('.update-notice')).toBeNull();
    updateFailed.set(true);
    await fixture.whenStable();

    const notice: HTMLElement = fixture.nativeElement.querySelector('.update-notice');
    expect(notice.textContent).toContain('目前顯示上次的內容');
    notice.querySelector('button')?.click();
    expect(load).toHaveBeenCalledTimes(1);
  });
});
