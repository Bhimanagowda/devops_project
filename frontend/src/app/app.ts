import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';

interface Student {
  id: number;
  student_name: string;
  class_name: string;
  subject1_mark: number;
  subject2_mark: number;
  result: string;
  pending?: boolean;
}

interface ApiResponse<T> {
  success: boolean;
  message: string;
  data: T;
}

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrl: './app.css'
})
export class App implements OnInit {
  private http = inject(HttpClient);
  private apiUrl = '/api/students';

  students: Student[] = [];
  editingId: number | null = null;
  pendingRequests = 0;
  message = '';
  error = '';
  searchTerm = '';
  mobileMenuOpen = false;

  toggleMobileMenu(): void {
    this.mobileMenuOpen = !this.mobileMenuOpen;
  }

  closeMobileMenu(): void {
    this.mobileMenuOpen = false;
  }

  get filteredStudents(): Student[] {
    const query = this.searchTerm.trim().toLowerCase();
    if (!query) return this.students;
    return this.students.filter(student =>
      student.student_name.toLowerCase().includes(query) ||
      student.class_name.toLowerCase().includes(query)
    );
  }

  get averageScore(): number {
    if (!this.students.length) return 0;
    const total = this.students.reduce(
      (sum, student) => sum + Number(student.subject1_mark) + Number(student.subject2_mark),
      0
    );
    return Math.round(total / (this.students.length * 2));
  }

  get passingCount(): number {
    return this.students.filter(student => student.result.toLowerCase().includes('pass')).length;
  }

  get hasPendingChanges(): boolean {
    return this.pendingRequests > 0;
  }

  form = {
    student_name: '',
    class_name: '',
    subject1_mark: 0,
    subject2_mark: 0
  };

  ngOnInit(): void {
    this.loadStudents();
  }

  loadStudents(): void {
    this.error = '';
    this.http.get<ApiResponse<Student[]>>(this.apiUrl).subscribe({
      next: response => this.students = response.data,
      error: err => this.showError(err, 'Could not load students')
    });
  }

  saveStudent(): void {
    this.message = '';
    this.error = '';
    const editingId = this.editingId;
    const formValue = {
      student_name: this.form.student_name.trim(),
      class_name: this.form.class_name.trim(),
      subject1_mark: Number(this.form.subject1_mark),
      subject2_mark: Number(this.form.subject2_mark)
    };
    const original = editingId === null
      ? undefined
      : this.students.find(student => student.id === editingId);
    const optimisticId = editingId ?? -Date.now();
    const optimisticStudent: Student = {
      id: optimisticId,
      ...formValue,
      result: formValue.subject1_mark >= 35 && formValue.subject2_mark >= 35 ? 'Pass' : 'Fail',
      pending: true
    };

    this.students = editingId === null
      ? [...this.students, optimisticStudent]
      : this.students.map(student => student.id === editingId ? optimisticStudent : student);
    this.message = editingId === null
      ? `Adding ${formValue.student_name}â€¦`
      : `Updating ${formValue.student_name}â€¦`;
    this.cancelEdit();

    const request = editingId === null
      ? this.http.post<ApiResponse<Student>>(this.apiUrl, formValue)
      : this.http.put<ApiResponse<Student>>(`${this.apiUrl}/${editingId}`, formValue);

    this.pendingRequests++;
    request.subscribe({
      next: response => {
        this.pendingRequests--;
        this.message = response.message;
        this.students = this.students.map(student =>
          student.id === optimisticId ? { ...response.data, pending: false } : student
        );
      },
      error: err => {
        this.pendingRequests--;
        this.students = editingId === null
          ? this.students.filter(student => student.id !== optimisticId)
          : this.students.map(student => student.id === editingId && original ? original : student);
        this.form = formValue;
        this.editingId = editingId;
        this.showError(err, 'Could not save student');
      }
    });
  }

  editStudent(student: Student): void {
    this.editingId = student.id;
    this.form = {
      student_name: student.student_name,
      class_name: student.class_name,
      subject1_mark: student.subject1_mark,
      subject2_mark: student.subject2_mark
    };
    this.message = '';
    this.error = '';
  }

  getStudent(id: number): void {
    this.error = '';
    const student = this.students.find(candidate => candidate.id === id);
    if (student) {
      this.message = `${student.student_name} — Class ${student.class_name}, marks ${student.subject1_mark} and ${student.subject2_mark}, result: ${student.result}`;
      return;
    }

    this.http.get<ApiResponse<Student>>(`${this.apiUrl}/${id}`).subscribe({
      next: response => this.message = `${response.data.student_name} — Class ${response.data.class_name}, result: ${response.data.result}`,
      error: err => this.showError(err, 'Could not get student')
    });
  }

  deleteStudent(id: number): void {
    if (!confirm('Are you sure you want to delete this student?')) {
      return;
    }

    const deletedStudent = this.students.find(student => student.id === id);
    const deletedIndex = this.students.findIndex(student => student.id === id);
    this.students = this.students.filter(student => student.id !== id);
    if (this.editingId === id) this.cancelEdit();
    this.message = 'Deleting student...';

    this.pendingRequests++;
    this.http.delete<ApiResponse<null>>(`${this.apiUrl}/${id}`).subscribe({
      next: response => {
        this.pendingRequests--;
        this.message = response.message;
      },
      error: err => {
        this.pendingRequests--;
        if (deletedStudent) {
          const restored = [...this.students];
          restored.splice(Math.max(0, deletedIndex), 0, deletedStudent);
          this.students = restored;
        }
        this.showError(err, 'Could not delete student');
      }
    });
  }

  cancelEdit(): void {
    this.editingId = null;
    this.form = {
      student_name: '',
      class_name: '',
      subject1_mark: 0,
      subject2_mark: 0
    };
  }

  private showError(err: HttpErrorResponse, fallback: string): void {
    this.error = err.error?.message || fallback;
  }
}
