import { Routes } from '@angular/router';
import { adminGuard, authGuard, guestGuard, passwordChangeGuard } from './core/auth-guard';

export const routes: Routes = [
  {
    path: 'login',
    canActivate: [guestGuard],
    loadComponent: () => import('./features/login/login').then((m) => m.Login),
    title: '登入 · ng-den',
  },
  {
    path: 'change-password',
    canActivate: [passwordChangeGuard],
    loadComponent: () =>
      import('./features/change-password/change-password').then((m) => m.ChangePassword),
    title: '設定新密碼 · ng-den',
  },
  {
    path: '',
    canActivate: [authGuard],
    loadComponent: () => import('./shell/shell').then((m) => m.Shell),
    children: [
      {
        path: '',
        loadComponent: () => import('./features/home/home').then((m) => m.Home),
        title: '首頁 · ng-den',
      },
      {
        path: 'articles',
        loadComponent: () => import('./features/article-list/article-list').then((m) => m.ArticleList),
        title: '文章 · ng-den',
      },
      {
        path: 'articles/:id',
        loadComponent: () =>
          import('./features/article-reader/article-reader').then((m) => m.ArticleReader),
        title: '閱讀文章 · ng-den',
      },
      {
        path: 'gallery',
        loadComponent: () => import('./features/gallery/gallery').then((m) => m.Gallery),
        title: '圖片 · ng-den',
      },
      {
        path: 'gallery/:id',
        loadComponent: () => import('./features/image-detail/image-detail').then((m) => m.ImageDetail),
        title: '圖片詳情 · ng-den',
      },
      {
        path: 'account',
        loadComponent: () => import('./features/account/account').then((m) => m.Account),
        title: '我的 · ng-den',
      },
      {
        path: 'account/admin',
        canActivate: [adminGuard],
        loadComponent: () => import('./features/admin/admin').then((m) => m.Admin),
        title: '管理者模式 · ng-den',
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
