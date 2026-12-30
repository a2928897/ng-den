import { Component, DestroyRef, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Router, RouterLink } from '@angular/router';
import { AppUpdate } from '../../core/app-update';
import { currentAppUpdatedAt, currentAppVersion } from '../../core/app-version';
import { Auth } from '../../core/auth';
import { AutoScrollSpeed } from '../../core/auto-scroll-speed';
import { Catalog } from '../../core/catalog';
import { Layout } from '../../core/layout';

const REFRESH_RESULTS = {
  updated: '內容已更新',
  unchanged: '已是最新',
  failed: '更新失敗',
};

@Component({
  selector: 'app-account',
  imports: [MatButtonModule, RouterLink],
  templateUrl: './account.html',
  styleUrl: './account.scss',
})
export class Account {
  protected readonly auth = inject(Auth);
  protected readonly layout = inject(Layout);
  protected readonly autoScroll = inject(AutoScrollSpeed);
  private readonly router = inject(Router);
  private readonly catalog = inject(Catalog);
  private readonly appUpdate = inject(AppUpdate);
  private left = false;
  protected readonly versionLabel = currentAppVersion();
  protected readonly updatedLabel = currentAppUpdatedAt();
  protected readonly refreshing = signal(false);
  protected readonly refreshStatus = signal('');

  constructor() {
    inject(DestroyRef).onDestroy(() => (this.left = true));
  }

  protected async refresh(): Promise<void> {
    if (this.refreshing()) {
      return;
    }
    this.refreshing.set(true);
    this.refreshStatus.set('檢查中…');
    const [result] = await Promise.all([this.catalog.refresh(), this.appUpdate.check()]);
    // Leaving the page means the member has moved on, so do not reload under them.
    if (!this.left && this.auth.isAuthenticated() && (await this.appUpdate.apply())) {
      this.refreshStatus.set('正在更新 App…');
      return;
    }
    this.refreshing.set(false);
    this.refreshStatus.set(REFRESH_RESULTS[result]);
  }

  protected async logout(): Promise<void> {
    this.left = true;
    await this.auth.logout();
    await this.router.navigateByUrl('/login');
  }
}
