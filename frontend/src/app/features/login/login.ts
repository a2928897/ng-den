import { NgOptimizedImage } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { FormField, form, required, submit } from '@angular/forms/signals';
import { MatButtonModule } from '@angular/material/button';
import { Router } from '@angular/router';
import { Auth } from '../../core/auth';
import { Catalog } from '../../core/catalog';

@Component({
  selector: 'app-login',
  imports: [FormField, MatButtonModule, NgOptimizedImage],
  templateUrl: './login.html',
  styleUrl: './login.scss',
})
export class Login {
  private readonly auth = inject(Auth);
  private readonly catalog = inject(Catalog);
  private readonly router = inject(Router);

  protected readonly model = signal({ username: '', password: '' });
  protected readonly loginForm = form(this.model, (path) => {
    required(path.username, { message: '請輸入帳號' });
    required(path.password, { message: '請輸入密碼' });
  });
  protected readonly submitting = signal(false);
  protected readonly error = signal<string | null>(null);

  protected async onSubmit(event: Event): Promise<void> {
    event.preventDefault();
    this.error.set(null);
    await submit(this.loginForm, async () => {
      this.submitting.set(true);
      try {
        const member = await this.auth.login(this.model().username.trim(), this.model().password);
        if (!member.mustChangePassword) {
          void this.catalog.load();
        }
        await this.router.navigateByUrl(member.mustChangePassword ? '/change-password' : '/');
      } catch (error) {
        this.error.set(this.auth.errorMessage(error));
      } finally {
        this.submitting.set(false);
      }
    });
  }
}
