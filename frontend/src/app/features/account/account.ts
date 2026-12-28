import { Component, inject } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { Router, RouterLink } from '@angular/router';
import { currentAppUpdatedAt, currentAppVersion } from '../../core/app-version';
import { Auth } from '../../core/auth';
import { Layout } from '../../core/layout';

@Component({
  selector: 'app-account',
  imports: [MatButtonModule, RouterLink],
  templateUrl: './account.html',
  styleUrl: './account.scss',
})
export class Account {
  protected readonly auth = inject(Auth);
  protected readonly layout = inject(Layout);
  private readonly router = inject(Router);
  protected readonly versionLabel = currentAppVersion();
  protected readonly updatedLabel = currentAppUpdatedAt();

  protected async logout(): Promise<void> {
    await this.auth.logout();
    await this.router.navigateByUrl('/login');
  }
}
