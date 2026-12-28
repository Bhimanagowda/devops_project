import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, catchError, map, of, switchMap, tap } from 'rxjs';

interface ApiResponse<T> {
  success: boolean;
  message: string;
  data: T;
}

export interface AdminSession {
  id: number;
  username: string;
  csrf_token: string;
}

@Injectable({ providedIn: 'root' })
export class AdminAuthService {
  private readonly http = inject(HttpClient);
  readonly admin = signal<AdminSession | null>(null);
  readonly signInRequired = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  csrfToken = '';
  private sessionCheck?: Observable<AdminSession | null>;

  ensureSession(): Observable<AdminSession | null> {
    if (this.admin()) return of(this.admin());
    if (this.sessionCheck) return this.sessionCheck;

    this.sessionCheck = this.http.get<ApiResponse<{ csrf_token: string }>>('/api/auth/csrf').pipe(
      tap(response => this.csrfToken = response.data.csrf_token),
      switchMap(() => this.http.get<ApiResponse<AdminSession>>('/api/auth/me')),
      map(response => {
        this.csrfToken = response.data.csrf_token;
        this.admin.set(response.data);
        this.signInRequired.set(false);
        return response.data;
      }),
      catchError((err: HttpErrorResponse) => {
        this.admin.set(null);
        this.signInRequired.set(true);
        this.error.set(err.status === 401 ? '' : (err.error?.message || 'Could not verify the administrator session'));
        return of(null);
      }),
      tap(() => this.sessionCheck = undefined)
    );
    return this.sessionCheck;
  }

  login(username: string, password: string): Observable<boolean> {
    this.busy.set(true);
    this.error.set('');
    return this.http.get<ApiResponse<{ csrf_token: string }>>('/api/auth/csrf').pipe(
      tap(response => this.csrfToken = response.data.csrf_token),
      switchMap(() => this.http.post<ApiResponse<AdminSession>>('/api/auth/login', { username, password })),
      map(response => {
        this.csrfToken = response.data.csrf_token;
        this.admin.set(response.data);
        this.signInRequired.set(false);
        this.sessionCheck = undefined;
        return true;
      }),
      catchError((err: HttpErrorResponse) => {
        this.error.set(err.error?.message || 'Could not sign in');
        return of(false);
      }),
      tap(() => this.busy.set(false))
    );
  }

  logout(): Observable<void> {
    this.busy.set(true);
    return this.http.post<ApiResponse<null>>('/api/auth/logout', {}).pipe(
      map(() => undefined),
      catchError((err: HttpErrorResponse) => {
        this.error.set(err.error?.message || 'Could not sign out cleanly');
        return of(undefined);
      }),
      tap(() => {
        this.admin.set(null);
        this.signInRequired.set(true);
        this.sessionCheck = undefined;
        this.busy.set(false);
      })
    );
  }
}
