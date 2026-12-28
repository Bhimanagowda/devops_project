import { inject } from '@angular/core';
import { CanActivateFn } from '@angular/router';
import { map } from 'rxjs';
import { AdminAuthService } from './admin-auth.service';

export const adminGuard: CanActivateFn = () =>
  inject(AdminAuthService).ensureSession().pipe(map(admin => admin !== null));
