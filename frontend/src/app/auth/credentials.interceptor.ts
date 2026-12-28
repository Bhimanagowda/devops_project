import { HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { AdminAuthService } from './admin-auth.service';

export const credentialsInterceptor: HttpInterceptorFn = (request, next) => {
  const auth = inject(AdminAuthService);
  const unsafe = !['GET', 'HEAD', 'OPTIONS'].includes(request.method.toUpperCase());
  const headers = unsafe && auth.csrfToken
    ? request.headers.set('X-CSRF-Token', auth.csrfToken)
    : request.headers;
  return next(request.clone({ withCredentials: true, headers }));
};
