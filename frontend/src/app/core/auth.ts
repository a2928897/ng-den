import { HttpClient } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, readApiError } from './api';
import { LoginResponse, MemberProfile } from './models';

const REFRESH_KEY = 'ng-den.refreshToken';

@Service()
export class Auth {
  private readonly http = inject(HttpClient);
  private readonly accessTokenState = signal<string | null>(null);
  private readonly memberState = signal<MemberProfile | null>(null);
  private readonly restoringState = signal(true);
  private refreshInFlight: Promise<boolean> | null = null;

  readonly accessToken = this.accessTokenState.asReadonly();
  readonly member = this.memberState.asReadonly();
  readonly restoring = this.restoringState.asReadonly();
  readonly isAuthenticated = computed(() => this.memberState() !== null);
  readonly mustChangePassword = computed(() => this.memberState()?.mustChangePassword === true);
  readonly canWrite = computed(() => {
    const role = this.memberState()?.role;
    return role === 'owner' || role === 'admin' || role === 'member';
  });

  refreshToken(): string | null {
    return localStorage.getItem(REFRESH_KEY);
  }

  async restore(): Promise<void> {
    this.restoringState.set(true);
    try {
      if (!this.refreshToken()) {
        this.clearSession();
        return;
      }
      const ok = await this.refresh();
      if (!ok) {
        this.clearSession();
      }
    } finally {
      this.restoringState.set(false);
    }
  }

  async login(username: string, password: string): Promise<MemberProfile> {
    const response = await firstValueFrom(
      this.http.post<LoginResponse>(apiUrl('/api/v1/auth/login'), { username, password }),
    );
    this.applySession(response);
    return response.member;
  }

  async refresh(): Promise<boolean> {
    if (this.refreshInFlight) {
      return this.refreshInFlight;
    }
    const token = this.refreshToken();
    if (!token) {
      return false;
    }
    this.refreshInFlight = this.doRefresh(token).finally(() => {
      this.refreshInFlight = null;
    });
    return this.refreshInFlight;
  }

  async changePassword(oldPassword: string, newPassword: string): Promise<void> {
    const response = await firstValueFrom(
      this.http.put<LoginResponse>(apiUrl('/api/v1/me/password'), { oldPassword, newPassword }),
    );
    this.applySession(response);
  }

  async logout(): Promise<void> {
    const refreshToken = this.refreshToken();
    try {
      if (refreshToken && this.accessTokenState()) {
        await firstValueFrom(
          this.http.post(apiUrl('/api/v1/auth/logout'), { refreshToken }),
        );
      }
    } catch {
      // Local session still ends if the server cannot be reached.
    } finally {
      this.clearSession();
    }
  }

  clearSession(): void {
    this.accessTokenState.set(null);
    this.memberState.set(null);
    localStorage.removeItem(REFRESH_KEY);
  }

  errorMessage(error: unknown): string {
    return readApiError(error, '登入失敗');
  }

  private async doRefresh(refreshToken: string): Promise<boolean> {
    try {
      const response = await firstValueFrom(
        this.http.post<LoginResponse>(apiUrl('/api/v1/auth/refresh'), { refreshToken }),
      );
      this.applySession(response);
      return true;
    } catch {
      return false;
    }
  }

  private applySession(response: LoginResponse): void {
    this.accessTokenState.set(response.accessToken);
    this.memberState.set(response.member);
    localStorage.setItem(REFRESH_KEY, response.refreshToken);
  }
}
