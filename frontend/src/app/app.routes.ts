import { Routes } from '@angular/router';
import { StudentDashboard } from './dashboard/dashboard';
import { adminGuard } from './auth/admin.guard';

export const routes: Routes = [
  { path: '', component: StudentDashboard, canActivate: [adminGuard] },
  { path: '**', redirectTo: '' }
];
