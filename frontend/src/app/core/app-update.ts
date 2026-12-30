import { DOCUMENT, Service, inject } from '@angular/core';
import { SwUpdate } from '@angular/service-worker';

/** The service worker may never answer, for example after it failed to start. */
const CHECK_LIMIT_MS = 20000;
const BUNDLE = 'script[type="module"][src]';

/** Finds and applies a newer build of the reader itself. */
@Service()
export class AppUpdate {
  private readonly sw = inject(SwUpdate);
  private readonly document = inject(DOCUMENT);

  /** Downloads a newer build when one is published. Never rejects. */
  async check(): Promise<void> {
    await this.guarded(async () => {
      await this.sw.checkForUpdate();
      return true;
    });
  }

  /**
   * Reloads into the newer build, including one downloaded earlier in the
   * background. Resolves to false when this page already runs the newest build.
   */
  apply(): Promise<boolean> {
    return this.guarded(async (expired) => {
      await this.sw.activateUpdate();
      // activateUpdate() also reports true for a page opened before the worker
      // took control, so compare the hashed bundle names instead.
      const response = await fetch(new URL('index.html', this.document.baseURI), {
        cache: 'no-store',
      });
      if (!response.ok) {
        return false;
      }
      const latest = bundleOf(new DOMParser().parseFromString(await response.text(), 'text/html'));
      const running = bundleOf(this.document);
      if (expired() || !latest || !running || latest === running) {
        return false;
      }
      this.document.location.reload();
      return true;
    });
  }

  private async guarded(task: (expired: () => boolean) => Promise<boolean>): Promise<boolean> {
    if (!this.sw.isEnabled || !navigator.serviceWorker?.controller) {
      return false;
    }
    let expired = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const limit = new Promise<boolean>((resolve) => {
      timer = setTimeout(() => {
        expired = true;
        resolve(false);
      }, CHECK_LIMIT_MS);
    });
    try {
      return await Promise.race([task(() => expired).catch(() => false), limit]);
    } finally {
      clearTimeout(timer);
    }
  }
}

function bundleOf(page: Document): string {
  return [...page.querySelectorAll(BUNDLE)].map((script) => script.getAttribute('src')).join(' ');
}
