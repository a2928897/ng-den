import { DOCUMENT } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { SwUpdate } from '@angular/service-worker';
import { vi } from 'vitest';
import { AppUpdate } from './app-update';

const page = (bundle: string) => `<script src="${bundle}" type="module"></script>`;

describe('AppUpdate', () => {
  const reload = vi.fn();
  const sw = { isEnabled: true, checkForUpdate: vi.fn(), activateUpdate: vi.fn() };
  let update: AppUpdate;

  function serve(bundle: string): void {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(page(bundle))));
  }

  beforeEach(() => {
    reload.mockReset();
    sw.isEnabled = true;
    sw.checkForUpdate.mockReset().mockResolvedValue(false);
    sw.activateUpdate.mockReset().mockResolvedValue(true);
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { controller: {} },
    });
    const running = new DOMParser().parseFromString(page('main-OLD.js'), 'text/html');
    TestBed.configureTestingModule({
      providers: [
        { provide: SwUpdate, useValue: sw },
        {
          provide: DOCUMENT,
          useValue: {
            baseURI: 'https://example.com/app/',
            location: { reload },
            querySelectorAll: (selector: string) => running.querySelectorAll(selector),
          },
        },
      ],
    });
    update = TestBed.inject(AppUpdate);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    Reflect.deleteProperty(navigator, 'serviceWorker');
  });

  it('reloads into a newer build', async () => {
    serve('main-NEW.js');
    await expect(update.apply()).resolves.toBe(true);
    expect(fetch).toHaveBeenCalledWith(new URL('https://example.com/app/index.html'), {
      cache: 'no-store',
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('stays when the newest build is already running', async () => {
    serve('main-OLD.js');
    await expect(update.apply()).resolves.toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('treats failures and a missing service worker as no update', async () => {
    sw.checkForUpdate.mockRejectedValue(new Error('offline'));
    sw.activateUpdate.mockRejectedValue(new Error('offline'));
    await expect(update.check()).resolves.toBeUndefined();
    await expect(update.apply()).resolves.toBe(false);

    sw.isEnabled = false;
    await update.check();
    expect(sw.checkForUpdate).toHaveBeenCalledTimes(1);
  });
});
