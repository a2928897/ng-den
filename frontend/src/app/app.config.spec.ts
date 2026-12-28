import { provideHttpClient } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { restoreSessionAndPrefetchCatalog } from './app.config';
import { Auth } from './core/auth';
import { Catalog } from './core/catalog';

describe('restoreSessionAndPrefetchCatalog', () => {
  it('prefetches Catalog after an async session restore', async () => {
    let finishRestore: () => void = () => undefined;
    const restore = new Promise<void>((resolve) => {
      finishRestore = resolve;
    });
    const hydrate = vi.fn().mockResolvedValue(undefined);
    // The server check never finishes here; startup must not wait for it.
    const load = vi.fn().mockReturnValue(new Promise<void>(() => undefined));

    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        {
          provide: Auth,
          useValue: {
            restore: () => restore,
            isAuthenticated: () => true,
            mustChangePassword: () => false,
          },
        },
        { provide: Catalog, useValue: { hydrate, load } },
      ],
    });

    const pending = TestBed.runInInjectionContext(() => restoreSessionAndPrefetchCatalog());
    finishRestore();
    await pending;

    expect(hydrate).toHaveBeenCalledTimes(1);
    expect(load).toHaveBeenCalledTimes(1);
    expect(hydrate.mock.invocationCallOrder[0]).toBeLessThan(load.mock.invocationCallOrder[0] ?? 0);
  });
});
