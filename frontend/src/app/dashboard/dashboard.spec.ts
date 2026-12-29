import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { StudentDashboard } from './dashboard';

describe('StudentDashboard add student', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [StudentDashboard],
      providers: [provideHttpClient(), provideHttpClientTesting()]
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('requires all three files before posting a new student', () => {
    const fixture = TestBed.createComponent(StudentDashboard);
    const dashboard = fixture.componentInstance;
    dashboard.form = {
      student_name: 'Asha Rao',
      class_name: '10A',
      subject1_mark: 88,
      subject2_mark: 91
    };

    dashboard.saveStudent();
    dashboard.saveStudent();

    http.expectNone('/api/students');
    expect(dashboard.newStudentFileErrors.profile).toBe('Choose a profile image.');
    expect(dashboard.newStudentFileErrors['marks-card']).toBe('Choose a marks card.');
    expect(dashboard.newStudentFileErrors.video).toBe('Choose a student video.');
    expect(dashboard.error).toContain('required field');
  });

  it('keeps new-student file inputs alongside student fields and row-level file controls', () => {
    const fixture = TestBed.createComponent(StudentDashboard);
    const dashboard = fixture.componentInstance;
    dashboard.students = [{
      id: 64,
      student_name: 'Ravi Kumar',
      class_name: '9B',
      subject1_mark: 70,
      subject2_mark: 71,
      result: 'Pass'
    }];
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('.new-student-files input[type="file"]').length).toBe(3);
    expect(fixture.nativeElement.querySelectorAll('.student-directory-table tbody input[type="file"]').length).toBe(3);
    expect(fixture.nativeElement.querySelectorAll('.mobile-student-list input[type="file"]').length).toBe(3);
    expect(fixture.nativeElement.querySelectorAll('.new-student-files input[type="file"]')[1].getAttribute('accept')).toContain('.png');

    const editButton = fixture.nativeElement.querySelector('button[title="Edit student"]') as HTMLButtonElement;
    editButton.click();
    fixture.detectChanges();

    expect(dashboard.editingId).toBe(64);
    expect(fixture.nativeElement.querySelectorAll('.new-student-files input[type="file"]').length).toBe(0);
    expect(fixture.nativeElement.querySelectorAll('.edit-student-files').length).toBe(0);
  });

  it('posts one multipart request with all student fields and files, then refreshes the table', () => {
    const fixture = TestBed.createComponent(StudentDashboard);
    const dashboard = fixture.componentInstance;
    dashboard.form = {
      student_name: 'Maya Rao',
      class_name: '8A',
      subject1_mark: 81,
      subject2_mark: 86
    };
    const staged = {
      profile: new File([new Uint8Array([255, 216, 255])], 'maya.jpg', { type: 'image/jpeg' }),
      'marks-card': new File([new Uint8Array([137, 80, 78, 71])], 'marks.png', { type: 'image/png' }),
      video: new File([new Uint8Array([0, 0, 0, 24])], 'intro.mp4', { type: 'video/mp4' })
    };
    for (const type of dashboard.fileTypes) {
      dashboard.selectNewStudentFile(type, { target: { files: [staged[type]], value: '' } } as unknown as Event);
    }

    dashboard.saveStudent();
    const create = http.expectOne(request => request.url === '/api/students' && request.method === 'POST');
    expect(create.request.body instanceof FormData).toBe(true);
    expect(create.request.body.get('student_name')).toBe('Maya Rao');
    expect(create.request.body.get('class_name')).toBe('8A');
    expect(create.request.body.get('subject1_mark')).toBe('81');
    expect(create.request.body.get('subject2_mark')).toBe('86');
    expect((create.request.body.get('profile_image') as File).name).toBe('maya.jpg');
    expect((create.request.body.get('marks_card') as File).name).toBe('marks.png');
    expect((create.request.body.get('student_video') as File).name).toBe('intro.mp4');
    expect(create.request.headers.has('Content-Type')).toBe(false);
    expect(http.match(request => request.url.includes('/files/'))).toHaveLength(0);

    create.flush({
      success: true,
      message: 'Student created successfully with all three files',
      data: {
        id: 75,
        student_name: 'Maya Rao',
        class_name: '8A',
        subject1_mark: 81,
        subject2_mark: 86,
        result: 'Pass',
        profile_image_url: '/api/students/75/files/profile/content',
        marks_card_url: '/api/students/75/files/marks-card/content',
        video_url: '/api/students/75/files/video/content'
      }
    });
    const refresh = http.expectOne(request => request.url === '/api/students' && request.method === 'GET');
    refresh.flush({
      success: true,
      message: 'Students retrieved successfully',
      data: [{
        id: 75,
        student_name: 'Maya Rao',
        class_name: '8A',
        subject1_mark: 81,
        subject2_mark: 86,
        result: 'Pass',
        profile_image_url: '/api/students/75/files/profile/content',
        marks_card_url: '/api/students/75/files/marks-card/content',
        video_url: '/api/students/75/files/video/content'
      }]
    });
    const firstFiles = http.expectOne('/api/students/75/files');
    firstFiles.flush({
      success: true,
      message: 'Student files retrieved successfully',
      data: {
        profile: { available: true, filename: 'maya.jpg', content_type: 'image/jpeg', size_bytes: 3 },
        'marks-card': { available: true, filename: 'marks.png', content_type: 'image/png', size_bytes: 4 },
        video: { available: true, filename: 'intro.mp4', content_type: 'video/mp4', size_bytes: 4 }
      }
    });
    for (const type of dashboard.fileTypes) {
      http.expectOne(`/api/students/75/files/${type}/url`).flush({
        success: true,
        message: 'Secure file link created',
        data: { url: `https://private.example.test/${type}`, expires_in: 300 }
      });
    }

    expect(dashboard.editingId).toBeNull();
    expect(dashboard.form.student_name).toBe('');
    expect(dashboard.hasFileUploads).toBe(false);
    expect(dashboard.message).toBe('Student created successfully with all three files');
    expect(dashboard.getStudentFile(75, 'profile').available).toBe(true);
    expect(dashboard.getStudentFile(75, 'marks-card').available).toBe(true);
    expect(dashboard.getStudentFile(75, 'video').available).toBe(true);
  });

  it('opens the student-specific video URL in the row preview player', () => {
    const fixture = TestBed.createComponent(StudentDashboard);
    const dashboard = fixture.componentInstance;
    dashboard.students = [{
      id: 88,
      student_name: 'Local Test Student',
      class_name: '10A',
      subject1_mark: 80,
      subject2_mark: 82,
      result: 'Pass'
    }];
    dashboard.studentFiles[88] = {
      profile: { available: false, filename: null, content_type: null, size_bytes: null, progress: 0, uploading: false, error: '' },
      'marks-card': { available: false, filename: null, content_type: null, size_bytes: null, progress: 0, uploading: false, error: '' },
      video: { available: true, filename: 'student.mp4', content_type: 'video/mp4', size_bytes: 32, urlExpiresAt: Date.now() - 1, progress: 0, uploading: false, error: '' }
    };

    dashboard.openStudentFile(88, 'video');
    const link = http.expectOne('/api/students/88/files/video/url');
    link.flush({
      success: true,
      message: 'Student file link created',
      data: { url: '/api/students/88/files/video/content', expires_in: 0 }
    });
    fixture.detectChanges();

    const player = fixture.nativeElement.querySelector('.file-preview-dialog video') as HTMLVideoElement;
    expect(player).not.toBeNull();
    expect(player.getAttribute('src')).toBe('/api/students/88/files/video/content');
    expect(dashboard.filePreview?.studentId).toBe(88);
  });

  it('requests a fresh secure URL when a preview media URL expires', () => {
    const fixture = TestBed.createComponent(StudentDashboard);
    const dashboard = fixture.componentInstance;
    dashboard.studentFiles[89] = {
      profile: { available: false, filename: null, content_type: null, size_bytes: null, progress: 0, uploading: false, error: '' },
      'marks-card': { available: false, filename: null, content_type: null, size_bytes: null, progress: 0, uploading: false, error: '' },
      video: { available: true, filename: 'student.mp4', content_type: 'video/mp4', size_bytes: 32, progress: 0, uploading: false, error: '' }
    };
    dashboard.filePreview = {
      studentId: 89,
      studentName: 'Preview Student',
      type: 'video',
      url: 'https://s3.example.test/expired'
    };

    dashboard.refreshFilePreviewUrl();
    http.expectOne('/api/students/89/files/video/url').flush({
      success: true,
      message: 'Student file link created',
      data: { url: 'https://s3.example.test/refreshed', expires_in: 300 }
    });

    expect(dashboard.filePreview?.url).toBe('https://s3.example.test/refreshed');
    expect(dashboard.getStudentFile(89, 'video').url).toBe('https://s3.example.test/refreshed');
    expect(dashboard.getStudentFile(89, 'video').urlExpiresAt).toBeGreaterThan(Date.now());
  });
});
