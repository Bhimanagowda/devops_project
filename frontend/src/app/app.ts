import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router, RouterOutlet } from '@angular/router';
import { AdminAuthService } from './auth/admin-auth.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.css'
})
export class App {
  readonly auth = inject(AdminAuthService);
  username = '';
  password = '';

  constructor(private readonly router: Router) {}

  signIn(): void {
    this.auth.login(this.username.trim(), this.password).subscribe(success => {
      if (!success) return;
      this.password = '';
      this.router.navigateByUrl('/');
    });
  }
}
