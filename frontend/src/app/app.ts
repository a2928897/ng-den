import { afterNextRender, Component, inject, signal } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { Auth } from './core/auth';
import { BootSplash } from './shell/boot-splash/boot-splash';

const SPLASH_MS = 1000;

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, BootSplash],
  templateUrl: './app.html',
})
export class App {
  private readonly auth = inject(Auth);
  protected readonly showSplash = signal(this.auth.isAuthenticated());

  constructor() {
    afterNextRender(() => this.finishBootSplash());
  }

  private finishBootSplash(): void {
    document.documentElement.classList.remove('boot-pending');
    document.getElementById('boot-splash')?.remove();
    if (!this.auth.isAuthenticated()) {
      this.showSplash.set(false);
      return;
    }
    window.setTimeout(() => this.showSplash.set(false), SPLASH_MS);
  }
}
