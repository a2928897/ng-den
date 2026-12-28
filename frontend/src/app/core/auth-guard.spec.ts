import { TestBed } from '@angular/core/testing';
import { CanActivateFn, provideRouter, UrlTree } from '@angular/router';
import { Auth } from './auth';
import { adminGuard, authGuard } from './auth-guard';

describe('authGuard', () => {
  const executeGuard: CanActivateFn = (...guardParameters) =>
    TestBed.runInInjectionContext(() => authGuard(...guardParameters));

  beforeEach(() => {
    TestBed.configureTestingModule({});
  });

  it('should be created', () => {
    expect(executeGuard).toBeTruthy();
  });
});

describe('adminGuard', () => {
  function run(isAdmin: boolean): unknown {
    TestBed.configureTestingModule({
      providers: [provideRouter([]), { provide: Auth, useValue: { isAdmin: () => isAdmin } }],
    });
    return TestBed.runInInjectionContext(() => adminGuard({} as never, {} as never));
  }

  it('lets an admin in', () => {
    expect(run(true)).toBe(true);
  });

  it('sends other members back to the account page', () => {
    const result = run(false);
    expect(result).toBeInstanceOf(UrlTree);
    expect(String(result)).toBe('/account');
  });
});
