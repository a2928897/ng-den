import { afterNextRender, Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, NavigationError, Router, RouterOutlet } from '@angular/router';
import { filter, take } from 'rxjs';
import { Auth } from './core/auth';
import { BootSplash } from './shell/boot-splash/boot-splash';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, BootSplash],
  templateUrl: './app.html',
})
export class App {
  private readonly auth = inject(Auth);
  protected readonly showSplash = signal(this.auth.isAuthenticated());

  constructor() {
    afterNextRender(() => {
      document.documentElement.classList.remove('boot-pending');
      document.getElementById('boot-splash')?.remove();
    });
    // The splash only covers the time until the first page is ready.
    inject(Router)
      .events.pipe(
        filter((event) => event instanceof NavigationEnd || event instanceof NavigationError),
        take(1),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.showSplash.set(false));
  }
}
