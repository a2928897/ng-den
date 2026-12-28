import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject, untracked } from '@angular/core';
import { catchError, from, switchMap, throwError } from 'rxjs';
import { Auth } from './auth';

function isApiUrl(url: string): boolean {
  return url.includes('/api/');
}

function isPublicAuthUrl(url: string): boolean {
  return url.includes('/api/v1/auth/login') || url.includes('/api/v1/auth/refresh');
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (!isApiUrl(req.url) || isPublicAuthUrl(req.url)) {
    return next(req);
  }
  const auth = inject(Auth);
  const send = (token: string) =>
    next(req.clone({ setHeaders: { Authorization: `Bearer ${token}` } }));
  const refreshThenSend = () =>
    from(auth.refresh()).pipe(
      switchMap((ok) => {
        const token = untracked(auth.accessToken);
        if (ok && token) {
          return send(token);
        }
        // A kept refresh token means the server was unreachable, not that it refused.
        const status = auth.refreshToken() ? 0 : 401;
        return throwError(() => new HttpErrorResponse({ status, url: req.url }));
      }),
    );

  // Untracked: a request started inside an effect must not rerun it on token renewal.
  const token = untracked(auth.accessToken);
  if (!token) {
    return auth.refreshToken() ? refreshThenSend() : next(req);
  }
  return send(token).pipe(
    catchError((error: unknown) => {
      if (!(error instanceof HttpErrorResponse) || error.status !== 401 || !auth.refreshToken()) {
        return throwError(() => error);
      }
      return refreshThenSend();
    }),
  );
};
