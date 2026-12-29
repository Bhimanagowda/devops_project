import { CommonModule } from '@angular/common';
import { HttpClient, HttpErrorResponse, HttpEventType } from '@angular/common/http';
import { Component, effect, inject, OnDestroy } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AdminAuthService } from '../auth/admin-auth.service';

interface Student {
  id: number;
  student_name: string;
  class_name: string;
  subject1_mark: number;
  subject2_mark: number;
  result: string;
  profile_image_url?: string | null;
  marks_card_url?: string | null;
  video_url?: string | null;
  pending?: boolean;
}

interface ApiResponse<T> {
  success: boolean;
  message: string;
  data: T;
}

type StudentFileType = 'profile' | 'marks-card' | 'video';

interface StudentFile {
  available: boolean;
  filename: string | null;
  content_type: string | null;
  size_bytes: number | null;
  url?: string;
  urlExpiresAt?: number;
  progress: number;
  uploading: boolean;
  error: string;
}

interface FileUrlResponse {
  url: string;
  expires_in: number;
}

function fileUrlExpiry(expiresInSeconds: number): number {
  return expiresInSeconds > 0 ? Date.now() + expiresInSeconds * 1000 : Number.MAX_SAFE_INTEGER;
}

interface UploadedFileMetadata {
  available: boolean;
  filename: string | null;
  content_type: string | null;
  size_bytes: number | null;
}

interface StudentFilePreview {
  studentId: number;
  studentName: string;
  type: StudentFileType;
  url: string;
}

@Component({
  selector: 'app-student-dashboard',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './dashboard.html',
  styleUrl: '../app.css'
})
export class StudentDashboard implements OnDestroy {
  private http = inject(HttpClient);
  readonly auth = inject(AdminAuthService);
  private apiUrl = '/api/students';

  students: Student[] = [];
  editingId: number | null = null;
  pendingRequests = 0;
  message = '';
  error = '';
  searchTerm = '';
  mobileMenuOpen = false;
  readonly fileTypes: StudentFileType[] = ['profile', 'marks-card', 'video'];
  studentFiles: Record<number, Record<StudentFileType, StudentFile>> = {};
  studentFilesLoading: Record<number, boolean> = {};
  studentFilesErrors: Record<number, string> = {};
  newStudentFiles: Record<StudentFileType, File | null> = { profile: null, 'marks-card': null, video: null };
  newStudentFileErrors: Record<StudentFileType, string> = { profile: '', 'marks-card': '', video: '' };
  newStudentFilePreviewUrls: Record<StudentFileType, string> = { profile: '', 'marks-card': '', video: '' };
  newStudentFieldErrors: Record<string, string> = {};
  createProgress = 0;
  creatingStudent = false;
  private fileLoadVersions: Record<number, number> = {};
  filePreview: StudentFilePreview | null = null;

  fileLabel(type: StudentFileType): string {
    return type === 'profile' ? 'Profile image' : type === 'marks-card' ? 'Marks card' : 'Student video';
  }

  fileAccept(type: StudentFileType): string {
    if (type === 'video') return '.mp4,video/mp4';
    if (type === 'marks-card') return '.jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf';
    return '.jpg,.jpeg,.png,image/jpeg,image/png';
  }

  private emptyFile(): StudentFile {
    return { available: false, filename: null, content_type: null, size_bytes: null, progress: 0, uploading: false, error: '' };
  }

  private validateFile(type: StudentFileType, file: File, allowMarksCardPdf = true): string {
    const extension = file.name.split('.').pop()?.toLowerCase() ?? '';
    const allowed = type === 'video'
      ? ['mp4']
      : type === 'marks-card'
        ? (allowMarksCardPdf ? ['jpg', 'jpeg', 'png', 'pdf'] : ['jpg', 'jpeg', 'png'])
        : ['jpg', 'jpeg', 'png'];
    const maxBytes = type === 'video' ? 100 * 1024 * 1024 : 8 * 1024 * 1024;
    if (!allowed.includes(extension)) return `Choose a ${allowed.join(', ')} file.`;
    if (file.size === 0) return 'The selected file is empty.';

    const allowedMimeTypes = type === 'video'
      ? ['video/mp4']
      : type === 'marks-card'
        ? ['image/jpeg', 'image/png', 'application/pdf']
        : ['image/jpeg', 'image/png'];
    if (file.type && !allowedMimeTypes.includes(file.type.toLowerCase())) {
      return 'The selected file type does not match the required format.';
    }
    if (file.size > maxBytes) {
      return `File is too large. Maximum size is ${Math.floor(maxBytes / (1024 * 1024))} MB.`;
    }
    return '';
  }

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

  get hasFileUploads(): boolean {
    return Object.values(this.studentFiles).some(files => this.fileTypes.some(type => files[type].uploading));
  }

  form = {
    student_name: '',
    class_name: '',
    subject1_mark: 0,
    subject2_mark: 0
  };

  constructor() {
    effect(() => {
      if (this.auth.admin()) this.loadStudents();
    });
  }

  ngOnDestroy(): void {
    for (const type of this.fileTypes) this.revokeNewStudentPreview(type);
  }

  loadStudents(): void {
    this.error = '';
    this.http.get<ApiResponse<Student[]>>(this.apiUrl).subscribe({
      next: response => {
        this.students = response.data;
        for (const student of this.students) this.loadStudentFiles(student.id);
      },
      error: err => this.showError(err, 'Could not load students')
    });
  }

  saveStudent(): void {
    if (this.pendingRequests > 0 || this.hasFileUploads) return;
    this.message = '';
    this.error = '';
    const editingId = this.editingId;
    const formValue = {
      student_name: this.form.student_name.trim(),
      class_name: this.form.class_name.trim(),
      subject1_mark: Number(this.form.subject1_mark),
      subject2_mark: Number(this.form.subject2_mark)
    };
    if (editingId === null) {
      this.createStudentWithFiles(formValue);
      return;
    }

    const original = editingId === null
      ? undefined
      : this.students.find(student => student.id === editingId);
    if (editingId !== null) {
      const optimisticStudent: Student = {
        id: editingId,
        ...formValue,
        result: formValue.subject1_mark >= 35 && formValue.subject2_mark >= 35 ? 'Pass' : 'Fail',
        pending: true
      };
      this.students = this.students.map(student => student.id === editingId ? optimisticStudent : student);
    }
    this.cancelEdit();

    const request = this.http.put<ApiResponse<Student>>(`${this.apiUrl}/${editingId}`, formValue);

    this.pendingRequests++;
    request.subscribe({
      next: response => {
        this.pendingRequests--;
        this.message = response.message;
        this.students = this.students.map(student =>
          student.id === editingId ? { ...response.data, pending: false } : student
        );
      },
      error: err => {
        this.pendingRequests--;
        if (editingId !== null) {
          this.students = this.students.map(student => student.id === editingId && original ? original : student);
        }
        this.form = formValue;
        this.editingId = editingId;
        this.showError(err, 'Could not save student');
      }
    });
  }

  private createStudentWithFiles(formValue: Pick<Student, 'student_name' | 'class_name' | 'subject1_mark' | 'subject2_mark'>): void {
    this.newStudentFieldErrors = {};
    const errors: Record<string, string> = {};
    if (!formValue.student_name) errors['student_name'] = 'Enter the student name.';
    if (!formValue.class_name) errors['class_name'] = 'Enter the class.';
    const mark1 = String(this.form.subject1_mark ?? '').trim();
    const mark2 = String(this.form.subject2_mark ?? '').trim();
    if (!/^\d+$/.test(mark1) || Number(mark1) > 100) errors['subject1_mark'] = 'Enter a whole number from 0 to 100.';
    if (!/^\d+$/.test(mark2) || Number(mark2) > 100) errors['subject2_mark'] = 'Enter a whole number from 0 to 100.';
    for (const type of this.fileTypes) {
      if (!this.newStudentFiles[type]) {
        this.newStudentFileErrors[type] = this.newStudentFileErrors[type] || `Choose a ${this.fileLabel(type).toLowerCase()}.`;
      }
    }
    this.newStudentFieldErrors = errors;
    if (Object.keys(errors).length || this.fileTypes.some(type => !this.newStudentFiles[type] || this.newStudentFileErrors[type])) {
      this.error = 'Complete each required field and choose valid files before adding the student.';
      return;
    }

    const body = new FormData();
    body.append('student_name', formValue.student_name);
    body.append('class_name', formValue.class_name);
    body.append('subject1_mark', String(formValue.subject1_mark));
    body.append('subject2_mark', String(formValue.subject2_mark));
    const profile = this.newStudentFiles.profile;
    const marksCard = this.newStudentFiles['marks-card'];
    const video = this.newStudentFiles.video;
    if (profile) body.append('profile_image', profile, profile.name);
    if (marksCard) body.append('marks_card', marksCard, marksCard.name);
    if (video) body.append('student_video', video, video.name);

    this.creatingStudent = true;
    this.createProgress = 0;
    this.pendingRequests++;
    this.http.post<ApiResponse<Student>>(this.apiUrl, body, {
      observe: 'events',
      reportProgress: true
    }).subscribe({
      next: event => {
        if (event.type === HttpEventType.UploadProgress) {
          this.createProgress = event.total ? Math.round(event.loaded * 100 / event.total) : 0;
        } else if (event.type === HttpEventType.Response && event.body) {
          this.pendingRequests--;
          this.creatingStudent = false;
          this.createProgress = 100;
          this.message = event.body.message || 'Student added successfully with all three files.';
          this.error = '';
          this.students = [...this.students.filter(student => student.id !== event.body!.data.id), event.body.data];
          this.clearNewStudentFiles();
          this.cancelEdit();
          this.loadStudents();
        }
      },
      error: err => {
        this.pendingRequests--;
        this.creatingStudent = false;
        this.createProgress = 0;
        this.showError(err, 'Could not add student');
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

  selectNewStudentFile(type: StudentFileType, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    this.newStudentFileErrors[type] = '';
    this.revokeNewStudentPreview(type);
    if (!file) {
      this.newStudentFiles[type] = null;
      return;
    }
    const validationError = this.validateFile(type, file, false);
    if (validationError) {
      this.newStudentFiles[type] = null;
      this.newStudentFileErrors[type] = validationError;
      return;
    }
    this.newStudentFiles[type] = file;
    if ((type === 'video' || file.type.startsWith('image/')) && typeof URL.createObjectURL === 'function') {
      this.newStudentFilePreviewUrls[type] = URL.createObjectURL(file);
    }
  }

  private revokeNewStudentPreview(type: StudentFileType): void {
    const url = this.newStudentFilePreviewUrls[type];
    if (url) URL.revokeObjectURL(url);
    this.newStudentFilePreviewUrls[type] = '';
  }

  private clearNewStudentFiles(): void {
    for (const type of this.fileTypes) this.revokeNewStudentPreview(type);
    this.newStudentFiles = { profile: null, 'marks-card': null, video: null };
    this.newStudentFileErrors = { profile: '', 'marks-card': '', video: '' };
    this.newStudentFieldErrors = {};
    for (const element of document.querySelectorAll<HTMLInputElement>('.new-student-files input[type="file"]')) {
      element.value = '';
    }
  }

  viewStudent(student: Student): void {
    this.error = '';
    this.message = `${student.student_name} — Class ${student.class_name}, marks ${student.subject1_mark} and ${student.subject2_mark}, result: ${student.result}`;
  }

  getStudentFile(studentId: number, type: StudentFileType): StudentFile {
    return this.studentFiles[studentId]?.[type] ?? this.emptyFile();
  }

  private setStudentFile(studentId: number, type: StudentFileType, file: StudentFile): void {
    const current = this.studentFiles[studentId] ?? {
      profile: this.emptyFile(),
      'marks-card': this.emptyFile(),
      video: this.emptyFile()
    };
    this.studentFiles[studentId] = { ...current, [type]: file };
  }

  private loadStudentFiles(studentId: number): void {
    const requestVersion = (this.fileLoadVersions[studentId] ?? 0) + 1;
    this.fileLoadVersions[studentId] = requestVersion;
    this.studentFilesLoading[studentId] = true;
    this.studentFilesErrors[studentId] = '';
    this.http.get<ApiResponse<Record<StudentFileType, Omit<StudentFile, 'url' | 'urlExpiresAt' | 'progress' | 'uploading' | 'error'>>>>(
      `${this.apiUrl}/${studentId}/files`
    ).subscribe({
      next: response => {
        if (this.fileLoadVersions[studentId] !== requestVersion) return;
        this.studentFilesLoading[studentId] = false;
        const previousFiles = this.studentFiles[studentId];
        const mergeFile = (type: StudentFileType, serverFile: Omit<StudentFile, 'url' | 'urlExpiresAt' | 'progress' | 'uploading' | 'error'>): StudentFile => {
          const previousFile = previousFiles?.[type];
          return {
            ...this.emptyFile(),
            ...serverFile,
            ...(previousFile?.uploading ? {
              uploading: true,
              progress: previousFile.progress,
              error: previousFile.error
            } : {})
          };
        };
        this.studentFiles[studentId] = {
          profile: mergeFile('profile', response.data.profile),
          'marks-card': mergeFile('marks-card', response.data['marks-card']),
          video: mergeFile('video', response.data.video)
        };
        for (const type of this.fileTypes) {
          if (this.studentFiles[studentId][type].available) {
            this.refreshStudentFileUrl(studentId, type);
          }
        }
      },
      error: err => {
        if (this.fileLoadVersions[studentId] !== requestVersion) return;
        this.studentFilesLoading[studentId] = false;
        this.studentFilesErrors[studentId] = this.apiErrorMessage(err, 'Could not load this student’s files');
      }
    });
  }

  private refreshStudentFileUrl(studentId: number, type: StudentFileType): void {
    this.http.get<ApiResponse<FileUrlResponse>>(`${this.apiUrl}/${studentId}/files/${type}/url`).subscribe({
      next: response => {
        const current = this.getStudentFile(studentId, type);
        const refreshedFile = {
          ...current,
          url: response.data.url,
          urlExpiresAt: fileUrlExpiry(response.data.expires_in),
          error: ''
        };
        this.setStudentFile(studentId, type, refreshedFile);
      },
      error: err => {
        const current = this.getStudentFile(studentId, type);
        this.setStudentFile(studentId, type, { ...current, error: this.apiErrorMessage(err, 'Could not create a secure file link') });
      }
    });
  }

  refreshProfileThumbnail(studentId: number): void {
    const profile = this.getStudentFile(studentId, 'profile');
    if (!profile.available || (profile.urlExpiresAt ?? 0) > Date.now() + 5000) return;
    this.refreshStudentFileUrl(studentId, 'profile');
  }

  refreshFilePreviewUrl(): void {
    const preview = this.filePreview;
    if (!preview) return;
    const current = this.getStudentFile(preview.studentId, preview.type);
    if ((current.urlExpiresAt ?? 0) > Date.now() + 5000) return;
    this.http.get<ApiResponse<FileUrlResponse>>(`${this.apiUrl}/${preview.studentId}/files/${preview.type}/url`).subscribe({
      next: response => {
        if (
          this.filePreview?.studentId !== preview.studentId ||
          this.filePreview.type !== preview.type ||
          this.filePreview.url !== preview.url
        ) return;
        this.filePreview = { ...preview, url: response.data.url };
        const current = this.getStudentFile(preview.studentId, preview.type);
        this.setStudentFile(preview.studentId, preview.type, {
          ...current,
          url: response.data.url,
          urlExpiresAt: fileUrlExpiry(response.data.expires_in),
          error: ''
        });
      },
      error: err => {
        const current = this.getStudentFile(preview.studentId, preview.type);
        this.setStudentFile(preview.studentId, preview.type, {
          ...current,
          error: this.apiErrorMessage(err, 'Could not refresh the secure file link')
        });
      }
    });
  }

  openStudentFile(studentId: number, type: StudentFileType): void {
    const student = this.students.find(candidate => candidate.id === studentId);
    if (!student) return;
    this.http.get<ApiResponse<FileUrlResponse>>(`${this.apiUrl}/${studentId}/files/${type}/url`).subscribe({
      next: response => {
        const current = this.getStudentFile(studentId, type);
        this.setStudentFile(studentId, type, {
          ...current,
          url: response.data.url,
          urlExpiresAt: fileUrlExpiry(response.data.expires_in)
        });
        if (type === 'marks-card' && current.content_type === 'application/pdf') {
          window.open(response.data.url, '_blank', 'noopener,noreferrer');
          return;
        }
        this.filePreview = { studentId, studentName: student.student_name, type, url: response.data.url };
      },
      error: err => {
        const current = this.getStudentFile(studentId, type);
        this.setStudentFile(studentId, type, { ...current, error: this.apiErrorMessage(err, 'Could not open this file') });
      }
    });
  }

  downloadStudentFile(studentId: number, type: StudentFileType): void {
    this.http.get<ApiResponse<FileUrlResponse>>(`${this.apiUrl}/${studentId}/files/${type}/url?download=true`).subscribe({
      next: response => window.open(response.data.url, '_blank', 'noopener,noreferrer'),
      error: err => {
        const current = this.getStudentFile(studentId, type);
        this.setStudentFile(studentId, type, { ...current, error: this.apiErrorMessage(err, 'Could not download this file') });
      }
    });
  }

  closeFilePreview(): void {
    this.filePreview = null;
  }

  signOut(): void {
    this.auth.logout().subscribe(() => {
      this.students = [];
      this.studentFiles = {};
      this.closeFilePreview();
    });
  }

  uploadStudentFile(studentId: number, type: StudentFileType, event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;

    const validationError = this.validateFile(type, file);
    if (validationError) {
      const current = this.getStudentFile(studentId, type);
      this.setStudentFile(studentId, type, { ...current, error: validationError });
      return;
    }

    this.startStudentFileUpload(studentId, type, file);
  }

  private startStudentFileUpload(studentId: number, type: StudentFileType, file: File): void {
    const current = this.getStudentFile(studentId, type);
    this.setStudentFile(studentId, type, { ...current, uploading: true, progress: 0, error: '' });
    const body = new FormData();
    body.append('file', file, file.name);
    this.http.post<ApiResponse<UploadedFileMetadata>>(`${this.apiUrl}/${studentId}/files/${type}`, body, {
      observe: 'events',
      reportProgress: true
    }).subscribe({
      next: event => {
        if (event.type === HttpEventType.UploadProgress) {
          const progress = event.total ? Math.round(event.loaded * 100 / event.total) : 0;
          this.setStudentFile(studentId, type, { ...this.getStudentFile(studentId, type), progress });
        } else if (event.type === HttpEventType.Response) {
          this.message = event.body?.message || `${this.fileLabel(type)} uploaded for student ${studentId}`;
          this.error = '';
          this.setStudentFile(studentId, type, {
            ...this.getStudentFile(studentId, type),
            ...event.body?.data,
            uploading: false,
            progress: 100,
            error: ''
          });
          this.loadStudentFiles(studentId);
        }
      },
      error: err => {
        const message = this.apiErrorMessage(err, `Could not upload ${this.fileLabel(type).toLowerCase()}`);
        this.setStudentFile(studentId, type, { ...this.getStudentFile(studentId, type), uploading: false, error: message });
        this.error = message;
      }
    });
  }

  deleteStudentFile(studentId: number, type: StudentFileType): void {
    if (!confirm(`Delete this ${this.fileLabel(type).toLowerCase()} for student ${studentId}?`)) return;
    this.http.delete<ApiResponse<null>>(`${this.apiUrl}/${studentId}/files/${type}`).subscribe({
      next: response => {
        this.message = response.message;
        this.error = '';
        this.loadStudentFiles(studentId);
      },
      error: err => {
        const message = this.apiErrorMessage(err, 'Could not delete file');
        this.setStudentFile(studentId, type, { ...this.getStudentFile(studentId, type), error: message });
        this.error = message;
      }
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
        delete this.studentFiles[id];
        delete this.studentFilesErrors[id];
        delete this.studentFilesLoading[id];
        if (this.filePreview?.studentId === id) this.closeFilePreview();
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
    this.newStudentFieldErrors = {};
  }

  private showError(err: HttpErrorResponse, fallback: string): void {
    this.error = this.apiErrorMessage(err, fallback);
  }

  private apiErrorMessage(err: HttpErrorResponse, fallback: string): string {
    if (typeof err.error?.message === 'string') return err.error.message;
    if (err.status === 0) return 'Could not reach the backend. Check that Flask is running and try again.';
    if (err.status === 413) return 'The selected file is larger than the server allows.';
    return fallback;
  }
}
