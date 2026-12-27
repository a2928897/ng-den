import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, from, switchMap, throwError } from 'rxjs';
import { Auth } from './auth';

function isApiUrl(url: string): boolean {
  return url.includes('/api/');
}

function isPublicAuthUrl(url: string): boolean {
  return url.includes('/api/v1/auth/login') || url.includes('/api/v1/auth/refresh');
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(Auth);
  const token = auth.accessToken();
  const authed =
    token && isApiUrl(req.url) && !isPublicAuthUrl(req.url)
      ? req.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
      : req;

  return next(authed).pipe(
    catchError((error: unknown) => {
      if (
        !(error instanceof HttpErrorResponse) ||
        error.status !== 401 ||
        !isApiUrl(req.url) ||
        isPublicAuthUrl(req.url) ||
        !auth.refreshToken()
      ) {
        return throwError(() => error);
      }
      return from(auth.refresh()).pipe(
        switchMap((ok) => {
          const nextToken = auth.accessToken();
          if (!ok || !nextToken) {
            auth.clearSession();
            return throwError(() => error);
          }
          return next(req.clone({ setHeaders: { Authorization: `Bearer ${nextToken}` } }));
        }),
      );
    }),
  );
};
