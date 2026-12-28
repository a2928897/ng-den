import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom } from 'rxjs';
import { vi } from 'vitest';
import { Auth } from './auth';
import { authInterceptor } from './auth-interceptor';
import { LocalStore } from './local-store';
import { MemoryStore, saveTestSession, TEST_MEMBER, TEST_SESSION } from './local-store.testing';

describe('Auth', () => {
  let auth: Auth;
  let http: HttpTestingController;
  let store: MemoryStore;

  beforeEach(() => {
    localStorage.clear();
    store = new MemoryStore();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
        { provide: LocalStore, useValue: store },
      ],
    });
    auth = TestBed.inject(Auth);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
    localStorage.clear();
  });

  const expectRefresh = () =>
    http.expectOne((request) => request.url.endsWith('/api/v1/auth/refresh'));

  it('opens with the saved member before the server answers', async () => {
    saveTestSession();
    await auth.restore();

    expect(auth.restoring()).toBe(false);
    expect(auth.member()).toEqual(TEST_MEMBER);
    expect(auth.accessToken()).toBeNull();

    expectRefresh().flush(TEST_SESSION);
    await vi.waitFor(() => expect(auth.accessToken()).toBe('access-1'));
  });

  it('waits for the server when no member has been saved', async () => {
    localStorage.setItem('ng-den.refreshToken', 'refresh-1');
    const pending = auth.restore();

    expect(auth.restoring()).toBe(true);
    expectRefresh().flush(TEST_SESSION);
    await pending;

    expect(auth.member()).toEqual(TEST_MEMBER);
    expect(localStorage.getItem('ng-den.member')).toBe(JSON.stringify(TEST_MEMBER));
  });

  it('keeps the member signed in when the server cannot be reached', async () => {
    saveTestSession();
    await auth.restore();
    const refreshed = auth.refresh();
    expectRefresh().error(new ProgressEvent('error'));

    await expect(refreshed).resolves.toBe(false);
    expect(auth.isAuthenticated()).toBe(true);
    expect(auth.refreshToken()).toBe('refresh-1');
    expect(store.cleared).toEqual([]);
  });

  it('ends the session and clears saved content when the server rejects it', async () => {
    saveTestSession();
    const ended = vi.fn();
    auth.onSessionEnd(ended);
    await auth.restore();
    const refreshed = auth.refresh();
    expectRefresh().flush({ detail: '無效的登入狀態' }, { status: 401, statusText: 'Unauthorized' });

    await expect(refreshed).resolves.toBe(false);
    expect(auth.isAuthenticated()).toBe(false);
    expect(auth.refreshToken()).toBeNull();
    expect(localStorage.getItem('ng-den.member')).toBeNull();
    expect(ended).toHaveBeenCalledTimes(1);
    expect(store.cleared).toEqual([TEST_MEMBER.userId]);
  });

  it('ignores a session check that finishes after sign-out', async () => {
    saveTestSession();
    await auth.restore();
    const refreshed = auth.refresh();
    auth.clearSession();
    expectRefresh().flush(TEST_SESSION);

    await expect(refreshed).resolves.toBe(false);
    expect(auth.isAuthenticated()).toBe(false);
    expect(auth.refreshToken()).toBeNull();
  });

  it('holds requests until the background session check finishes', async () => {
    saveTestSession();
    await auth.restore();
    const response = firstValueFrom(TestBed.inject(HttpClient).get('/api/v1/members'));
    http.expectNone('/api/v1/members');

    expectRefresh().flush(TEST_SESSION);
    const request = await vi.waitFor(() => http.expectOne('/api/v1/members'));
    expect(request.request.headers.get('Authorization')).toBe('Bearer access-1');
    request.flush({ members: [] });
    await expect(response).resolves.toEqual({ members: [] });
  });

  it('reports a lost connection for requests that could not be authorized', async () => {
    saveTestSession();
    await auth.restore();
    const response = firstValueFrom(TestBed.inject(HttpClient).get('/api/v1/members'));
    const rejected = expect(response).rejects.toMatchObject({ status: 0 });
    expectRefresh().error(new ProgressEvent('error'));
    await rejected;
  });
});
