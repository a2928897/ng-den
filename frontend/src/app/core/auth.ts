import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Service, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, readApiError } from './api';
import { LocalStore } from './local-store';
import { LoginResponse, MemberProfile } from './models';

const REFRESH_KEY = 'ng-den.refreshToken';
const MEMBER_KEY = 'ng-den.member';

@Service()
export class Auth {
  private readonly http = inject(HttpClient);
  private readonly localStore = inject(LocalStore);
  private readonly accessTokenState = signal<string | null>(null);
  private readonly memberState = signal<MemberProfile | null>(null);
  private readonly restoringState = signal(true);
  private readonly sessionEndHandlers: Array<() => void> = [];
  private refreshInFlight: Promise<boolean> | null = null;

  readonly accessToken = this.accessTokenState.asReadonly();
  readonly member = this.memberState.asReadonly();
  readonly restoring = this.restoringState.asReadonly();
  readonly isAuthenticated = computed(() => this.memberState() !== null);
  readonly mustChangePassword = computed(() => this.memberState()?.mustChangePassword === true);
  /** Only decides what to show. The backend must check the role for every admin operation. */
  readonly isAdmin = computed(() => {
    const role = this.memberState()?.role;
    return role === 'owner' || role === 'admin';
  });
  readonly canWrite = computed(() => {
    const role = this.memberState()?.role;
    return role === 'owner' || role === 'admin' || role === 'member';
  });

  refreshToken(): string | null {
    return localStorage.getItem(REFRESH_KEY);
  }

  /** Runs when the member signs out or the server rejects the session. */
  onSessionEnd(handler: () => void): void {
    this.sessionEndHandlers.push(handler);
  }

  /**
   * Opens with the member saved on this device and checks the session in the
   * background. Waits for the server only when no member has been saved yet.
   */
  async restore(): Promise<void> {
    this.restoringState.set(true);
    try {
      if (!this.refreshToken()) {
        this.clearSession();
        return;
      }
      const saved = readSavedMember();
      if (saved) {
        this.memberState.set(saved);
        void this.refresh();
        return;
      }
      await this.refresh();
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

  /**
   * Resolves to false when no new access token was issued. The session ends
   * only if the server rejects it; a lost connection keeps the member signed in.
   */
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
      if (refreshToken) {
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
    const userId = this.memberState()?.userId ?? readSavedMember()?.userId;
    this.accessTokenState.set(null);
    this.memberState.set(null);
    localStorage.removeItem(REFRESH_KEY);
    localStorage.removeItem(MEMBER_KEY);
    for (const handler of this.sessionEndHandlers) {
      handler();
    }
    if (userId) {
      void this.localStore.clear(userId);
    }
  }

  errorMessage(error: unknown): string {
    return readApiError(error, '登入失敗');
  }

  private async doRefresh(refreshToken: string): Promise<boolean> {
    try {
      const response = await firstValueFrom(
        this.http.post<LoginResponse>(apiUrl('/api/v1/auth/refresh'), { refreshToken }),
      );
      // The member may have signed out while this request was running.
      if (this.refreshToken() !== refreshToken) {
        return false;
      }
      this.applySession(response);
      return true;
    } catch (error) {
      const rejected = error instanceof HttpErrorResponse && error.status === 401;
      if (rejected && this.refreshToken() === refreshToken) {
        this.clearSession();
      }
      return false;
    }
  }

  private applySession(response: LoginResponse): void {
    this.accessTokenState.set(response.accessToken);
    this.memberState.set(response.member);
    localStorage.setItem(REFRESH_KEY, response.refreshToken);
    localStorage.setItem(MEMBER_KEY, JSON.stringify(response.member));
  }
}

function readSavedMember(): MemberProfile | null {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(MEMBER_KEY) ?? 'null');
    const valid =
      typeof saved === 'object' &&
      saved !== null &&
      'userId' in saved &&
      typeof saved.userId === 'string' &&
      saved.userId.length > 0;
    return valid ? (saved as MemberProfile) : null;
  } catch {
    return null;
  }
}
