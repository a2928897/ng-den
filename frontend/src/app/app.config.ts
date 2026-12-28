import {
  ApplicationConfig,
  inject,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
  isDevMode,
} from '@angular/core';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import {
  provideRouter,
  withComponentInputBinding,
  withInMemoryScrolling,
  withViewTransitions,
} from '@angular/router';
import { routes } from './app.routes';
import { Auth } from './core/auth';
import { authInterceptor } from './core/auth-interceptor';
import { Catalog } from './core/catalog';
import { provideServiceWorker } from '@angular/service-worker';

/** Longest wait for the device cache, so a stuck browser store cannot block startup. */
const HYDRATE_LIMIT_MS = 1000;

/** Opens with the content saved on this device, then checks the server in the background. */
export async function restoreSessionAndPrefetchCatalog(): Promise<void> {
  const auth = inject(Auth);
  const catalog = inject(Catalog);
  await auth.restore();
  if (auth.isAuthenticated() && !auth.mustChangePassword()) {
    await Promise.race([
      catalog.hydrate(),
      new Promise<void>((resolve) => setTimeout(resolve, HYDRATE_LIMIT_MS)),
    ]);
    void catalog.load();
  }
}

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(withInterceptors([authInterceptor])),
    provideRouter(
      routes,
      withComponentInputBinding(),
      withViewTransitions(),
      withInMemoryScrolling({ scrollPositionRestoration: 'enabled' }),
    ),
    provideAppInitializer(() => restoreSessionAndPrefetchCatalog()),
    provideServiceWorker('ngsw-worker.js', {
      enabled: !isDevMode(),
      registrationStrategy: 'registerWhenStable:30000',
    }),
  ],
};
