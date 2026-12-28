import { Component, effect, inject, untracked } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Auth } from '../core/auth';
import { Catalog } from '../core/catalog';
import { Layout } from '../core/layout';

@Component({
  selector: 'app-shell',
  imports: [MatButtonModule, RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './shell.html',
  styleUrl: './shell.scss',
})
export class Shell {
  private readonly router = inject(Router);
  protected readonly layout = inject(Layout);
  protected readonly auth = inject(Auth);
  protected readonly catalog = inject(Catalog);

  protected readonly destinations = [
    { path: '/', label: '首頁', icon: 'home', exact: true },
    { path: '/articles', label: '文章', icon: 'menu_book', exact: false },
    { path: '/gallery', label: '圖片', icon: 'photo_library', exact: false },
    { path: '/account', label: '我的', icon: 'person', exact: false },
  ];

  constructor() {
    // The session is checked after the page opens, so its result can arrive here.
    effect(() => {
      const target = !this.auth.isAuthenticated()
        ? '/login'
        : this.auth.mustChangePassword()
          ? '/change-password'
          : null;
      if (target) {
        untracked(() => void this.router.navigateByUrl(target));
      }
    });
  }
}
