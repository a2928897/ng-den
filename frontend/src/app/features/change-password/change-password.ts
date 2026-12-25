import { Component, inject, signal } from '@angular/core';
import { FormField, form, minLength, required, submit } from '@angular/forms/signals';
import { MatButtonModule } from '@angular/material/button';
import { Router } from '@angular/router';
import { Auth } from '../../core/auth';
import { readApiError } from '../../core/api';

@Component({
  selector: 'app-change-password',
  imports: [FormField, MatButtonModule],
  templateUrl: './change-password.html',
  styleUrl: './change-password.scss',
})
export class ChangePassword {
  private readonly auth = inject(Auth);
  private readonly router = inject(Router);

  protected readonly model = signal({ oldPassword: '', newPassword: '' });
  protected readonly passwordForm = form(this.model, (path) => {
    required(path.oldPassword, { message: '請輸入目前密碼' });
    required(path.newPassword, { message: '請輸入新密碼' });
    minLength(path.newPassword, 8, { message: '密碼至少需要 8 個字元' });
  });
  protected readonly submitting = signal(false);
  protected readonly error = signal<string | null>(null);

  protected async onSubmit(event: Event): Promise<void> {
    event.preventDefault();
    this.error.set(null);
    await submit(this.passwordForm, async () => {
      this.submitting.set(true);
      try {
        await this.auth.changePassword(this.model().oldPassword, this.model().newPassword);
        await this.router.navigateByUrl('/');
      } catch (error) {
        this.error.set(readApiError(error, '無法更新密碼'));
      } finally {
        this.submitting.set(false);
      }
    });
  }
}
