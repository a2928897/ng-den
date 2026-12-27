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
    const load = vi.fn().mockResolvedValue(undefined);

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
        { provide: Catalog, useValue: { load } },
      ],
    });

    const pending = TestBed.runInInjectionContext(() => restoreSessionAndPrefetchCatalog());
    finishRestore();
    await pending;

    expect(load).toHaveBeenCalledTimes(1);
  });
});
