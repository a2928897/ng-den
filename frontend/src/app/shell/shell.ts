import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Auth } from '../core/auth';
import { Layout } from '../core/layout';

@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './shell.html',
  styleUrl: './shell.scss',
})
export class Shell {
  protected readonly layout = inject(Layout);
  protected readonly auth = inject(Auth);

  protected readonly destinations = [
    { path: '/', label: '首頁', icon: 'home', exact: true },
    { path: '/articles', label: '文章', icon: 'menu_book', exact: false },
    { path: '/gallery', label: '圖片', icon: 'photo_library', exact: false },
    { path: '/account', label: '我的', icon: 'person', exact: true },
  ];
}
