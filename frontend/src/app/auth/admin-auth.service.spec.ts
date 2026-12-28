import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { ActivatedRouteSnapshot, RouterStateSnapshot } from '@angular/router';
import { Observable } from 'rxjs';
import { AdminAuthService } from './admin-auth.service';
import { credentialsInterceptor } from './credentials.interceptor';
import { adminGuard } from './admin.guard';

describe('Admin authentication', () => {
  let auth: AdminAuthService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([credentialsInterceptor])),
        provideHttpClientTesting()
      ]
    });
    auth = TestBed.inject(AdminAuthService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('signs in with a CSRF token and includes cookies', () => {
    let signedIn = false;
    auth.login('school-admin', 'a-long-password').subscribe(value => signedIn = value);

    const csrf = http.expectOne('/api/auth/csrf');
    expect(csrf.request.withCredentials).toBe(true);
    csrf.flush({ success: true, message: 'ok', data: { csrf_token: 'anon-token' } });
    const login = http.expectOne('/api/auth/login');
    expect(login.request.method).toBe('POST');
    expect(login.request.withCredentials).toBe(true);
    expect(login.request.headers.get('X-CSRF-Token')).toBe('anon-token');
    login.flush({ success: true, message: 'ok', data: { id: 1, username: 'school-admin', csrf_token: 'admin-token' } });

    expect(signedIn).toBe(true);
    expect(auth.admin()?.username).toBe('school-admin');
    expect(auth.csrfToken).toBe('admin-token');
    expect(auth.signInRequired()).toBe(false);
  });

  it('signs out and clears the authenticated session in the UI', () => {
    auth.admin.set({ id: 1, username: 'school-admin', csrf_token: 'admin-token' });
    auth.csrfToken = 'admin-token';
    auth.signInRequired.set(false);
    auth.logout().subscribe();

    const logout = http.expectOne('/api/auth/logout');
    expect(logout.request.headers.get('X-CSRF-Token')).toBe('admin-token');
    expect(logout.request.withCredentials).toBe(true);
    logout.flush({ success: true, message: 'ok', data: null });
    expect(auth.admin()).toBeNull();
    expect(auth.signInRequired()).toBe(true);
  });

  it('shows an authentication error when login fails', () => {
    let signedIn = true;
    auth.login('school-admin', 'wrong-password').subscribe(value => signedIn = value);
    http.expectOne('/api/auth/csrf').flush({ success: true, message: 'ok', data: { csrf_token: 'anon-token' } });
    http.expectOne('/api/auth/login').flush(
      { success: false, message: 'Invalid username or password' },
      { status: 401, statusText: 'Unauthorized' }
    );
    expect(signedIn).toBe(false);
    expect(auth.error()).toBe('Invalid username or password');
    expect(auth.admin()).toBeNull();
  });

  it('blocks the dashboard route when there is no admin session', () => {
    let allowed = true;
    const result = TestBed.runInInjectionContext(() => adminGuard({} as ActivatedRouteSnapshot, {} as RouterStateSnapshot));
    if (result instanceof Observable) {
      result.subscribe(value => allowed = value === true);
    } else {
      allowed = result === true;
    }

    http.expectOne('/api/auth/csrf').flush({ success: true, message: 'ok', data: { csrf_token: 'anon-token' } });
    http.expectOne('/api/auth/me').flush(
      { success: false, message: 'Administrator authentication required' },
      { status: 401, statusText: 'Unauthorized' }
    );
    expect(allowed).toBe(false);
    expect(auth.signInRequired()).toBe(true);
  });
});
