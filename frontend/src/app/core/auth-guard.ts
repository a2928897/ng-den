import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { Auth } from './auth';

export const authGuard: CanActivateFn = async () => {
  const auth = inject(Auth);
  const router = inject(Router);
  if (auth.restoring()) {
    await auth.restore();
  }
  if (!auth.isAuthenticated()) {
    return router.parseUrl('/login');
  }
  if (auth.mustChangePassword()) {
    return router.parseUrl('/change-password');
  }
  return true;
};

/** Runs inside the shell, after authGuard has restored the session. */
export const adminGuard: CanActivateFn = () =>
  inject(Auth).isAdmin() || inject(Router).parseUrl('/account');

export const guestGuard: CanActivateFn = async () => {
  const auth = inject(Auth);
  const router = inject(Router);
  if (auth.restoring()) {
    await auth.restore();
  }
  if (!auth.isAuthenticated()) {
    return true;
  }
  if (auth.mustChangePassword()) {
    return router.parseUrl('/change-password');
  }
  return router.parseUrl('/');
};

export const passwordChangeGuard: CanActivateFn = async () => {
  const auth = inject(Auth);
  const router = inject(Router);
  if (auth.restoring()) {
    await auth.restore();
  }
  if (!auth.isAuthenticated()) {
    return router.parseUrl('/login');
  }
  if (!auth.mustChangePassword()) {
    return router.parseUrl('/');
  }
  return true;
};
