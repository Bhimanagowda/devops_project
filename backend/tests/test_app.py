import io
import os
import secrets
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(32))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as backend  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


class StudentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        backend.app.config.update(
            TESTING=True,
            MAX_IMAGE_UPLOAD_BYTES=64,
            MAX_VIDEO_UPLOAD_BYTES=128,
        )

    def setUp(self):
        self.upload_root = Path(__file__).resolve().parents[1] / "uploads" / ".tests"
        self.upload_root.mkdir(parents=True, exist_ok=True)
        self.created_local_files = []
        backend.app.config["UPLOAD_ROOT"] = self.upload_root
        self.app_context = backend.app.app_context()
        self.app_context.push()
        backend.db.session.remove()
        backend.db.drop_all()
        backend.db.create_all()
        self.admin = backend.Admin(
            username="admin-test",
            password_hash=generate_password_hash("unit-test-password-strong"),
        )
        self.student = backend.Student(
            student_name="Asha Rao",
            class_name="10A",
            subject1_mark=88,
            subject2_mark=91,
        )
        backend.db.session.add_all([self.admin, self.student])
        backend.db.session.commit()
        self.student_id = self.student.id
        self.client = backend.app.test_client()
        self.csrf_token = self.login(self.client)

    def tearDown(self):
        backend.db.session.remove()
        self.app_context.pop()
        for path in self.created_local_files:
            path.unlink(missing_ok=True)

    @staticmethod
    def image_jpeg():
        return b"\xff\xd8\xff\xe0" + b"jpeg-payload"

    @staticmethod
    def image_png():
        return b"\x89PNG\r\n\x1a\n" + b"png-payload"

    @staticmethod
    def video_mp4():
        return b"\x00\x00\x00\x18ftypisom" + b"mp4-payload"

    @staticmethod
    def marks_pdf():
        return b"%PDF-1.7\nstudent marks card"

    @staticmethod
    def login(client, username="admin-test", password="unit-test-password-strong"):
        csrf = client.get("/api/auth/csrf").get_json()["data"]["csrf_token"]
        response = client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
            headers={"X-CSRF-Token": csrf},
        )
        if response.status_code == 200:
            return response.get_json()["data"]["csrf_token"]
        return ""

    def upload(self, file_type, filename, payload):
        response = self.client.post(
            f"/api/students/{self.student_id}/files/{file_type}",
            data={"file": (io.BytesIO(payload), filename)},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf_token},
        )
        if response.status_code in (200, 201):
            student = backend.db.session.get(backend.Student, self.student_id)
            key_field = backend.FILE_TYPES[file_type]["student_key_field"]
            path = backend.local_file_path(self.student_id, file_type, getattr(student, key_field))
            if path is not None:
                self.created_local_files.append(path)
        return response

    def create_with_files(self, **overrides):
        payload = {
            "student_name": "Maya Rao",
            "class_name": "8A",
            "subject1_mark": "81",
            "subject2_mark": "86",
            "profile_image": (io.BytesIO(self.image_jpeg()), "maya.jpg", "image/jpeg"),
            "marks_card": (io.BytesIO(self.image_png()), "marks.png", "image/png"),
            "student_video": (io.BytesIO(self.video_mp4()), "intro.mp4", "video/mp4"),
        }
        payload.update(overrides)
        response = self.client.post(
            "/api/students",
            data=payload,
            headers={"X-CSRF-Token": self.csrf_token},
        )
        if response.status_code == 201:
            student = backend.db.session.get(backend.Student, response.get_json()["data"]["id"])
            for file_type, spec in backend.FILE_TYPES.items():
                path = backend.local_file_path(
                    student.id, file_type, getattr(student, spec["student_key_field"])
                )
                if path is not None:
                    self.created_local_files.append(path)
        return response

    def test_admin_login_invalid_login_logout_and_session_validation(self):
        anonymous = backend.app.test_client()
        csrf = anonymous.get("/api/auth/csrf").get_json()["data"]["csrf_token"]
        invalid = anonymous.post(
            "/api/auth/login",
            json={"username": "admin-test", "password": "wrong-password"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(anonymous.get("/api/auth/me").status_code, 401)

        csrf = anonymous.get("/api/auth/csrf").get_json()["data"]["csrf_token"]
        successful = anonymous.post(
            "/api/auth/login",
            json={"username": "admin-test", "password": "unit-test-password-strong"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(successful.status_code, 200)
        self.assertTrue(anonymous.get("/api/auth/me").get_json()["data"]["csrf_token"])
        csrf = anonymous.get("/api/auth/me").get_json()["data"]["csrf_token"]
        logout = anonymous.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(anonymous.get("/api/auth/me").status_code, 401)

    def test_student_crud_requires_admin_and_csrf(self):
        anonymous = backend.app.test_client()
        self.assertEqual(anonymous.get("/api/students").status_code, 401)
        self.assertEqual(anonymous.get(f"/api/students/{self.student_id}").status_code, 401)
        self.assertEqual(anonymous.post("/api/students", json={}).status_code, 401)
        self.assertEqual(anonymous.put(f"/api/students/{self.student_id}", json={}).status_code, 401)
        self.assertEqual(anonymous.delete(f"/api/students/{self.student_id}").status_code, 401)

        csrfless = self.client.post("/api/students", json={})
        self.assertEqual(csrfless.status_code, 403)
        missing_fields = self.client.post(
            "/api/students",
            json={"student_name": "Ravi"},
            headers={"X-CSRF-Token": self.csrf_token},
        )
        invalid_mark = self.client.post(
            "/api/students",
            json={"student_name": "Ravi", "class_name": "9B", "subject1_mark": 101, "subject2_mark": 71},
            headers={"X-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(missing_fields.status_code, 400)
        self.assertEqual(invalid_mark.status_code, 400)
        created = self.client.post(
            "/api/students",
            json={"student_name": "Ravi", "class_name": "9B", "subject1_mark": 70, "subject2_mark": 71},
            headers={"X-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()["data"]["result"], "Pass")
        student_id = created.get_json()["data"]["id"]
        self.assertEqual(self.client.get(f"/api/students/{student_id}").status_code, 200)
        updated = self.client.put(
            f"/api/students/{student_id}",
            json={"student_name": "Ravi Kumar"},
            headers={"X-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.get_json()["data"]["student_name"], "Ravi Kumar")
        deleted = self.client.delete(f"/api/students/{student_id}", headers={"X-CSRF-Token": self.csrf_token})
        self.assertEqual(deleted.status_code, 200)

    def test_multipart_create_saves_student_keys_and_serves_all_files(self):
        response = self.create_with_files()
        self.assertEqual(response.status_code, 201)
        result = response.get_json()["data"]
        created = backend.db.session.get(backend.Student, result["id"])
        self.assertEqual(created.student_name, "Maya Rao")
        self.assertEqual(created.class_name, "8A")
        self.assertEqual((created.subject1_mark, created.subject2_mark), (81, 86))
        self.assertEqual(created.result, "Pass")

        expected = {
            "profile_image_key": ("profile", self.image_jpeg(), "profile_image_url"),
            "marks_card_key": ("marks-card", self.image_png(), "marks_card_url"),
            "video_key": ("video", self.video_mp4(), "video_url"),
        }
        metadata = backend.db.session.get(backend.StudentFile, created.id)
        for key_field, (file_type, content, url_field) in expected.items():
            with self.subTest(file_type=file_type):
                key = getattr(created, key_field)
                self.assertTrue(key.startswith(f"students/{created.id}/{file_type}/"))
                file_path = Path(backend.app.config["UPLOAD_ROOT"], *key.split("/"))
                self.assertEqual(file_path.read_bytes(), content)
                self.assertEqual(getattr(metadata, key_field), key)
                self.assertEqual(result[url_field], f"/api/students/{created.id}/files/{file_type}/content")
                served = self.client.get(result[url_field])
                self.assertEqual(served.status_code, 200)
                self.assertEqual(served.data, content)
                served.close()

        fetched = self.client.get(f"/api/students/{created.id}").get_json()["data"]
        self.assertEqual(fetched["profile_image_url"], result["profile_image_url"])
        self.assertEqual(fetched["marks_card_url"], result["marks_card_url"])
        self.assertEqual(fetched["video_url"], result["video_url"])

    def test_multipart_create_rejects_missing_files_invalid_marks_and_pdf_marks_card(self):
        missing = self.create_with_files(student_video=None)
        self.assertEqual(missing.status_code, 400)
        self.assertIn("student video", missing.get_json()["message"])

        invalid_marks = self.create_with_files(subject1_mark="101")
        self.assertEqual(invalid_marks.status_code, 400)
        self.assertIn("0 to 100", invalid_marks.get_json()["message"])

        pdf_marks = self.create_with_files(
            marks_card=(io.BytesIO(self.marks_pdf()), "marks.pdf", "application/pdf")
        )
        self.assertEqual(pdf_marks.status_code, 400)
        self.assertIn("marks card must be", pdf_marks.get_json()["message"])
        self.assertEqual(backend.Student.query.count(), 1)

    def test_multipart_create_rolls_back_student_and_files_when_database_commit_fails(self):
        students_root = backend.app.config["UPLOAD_ROOT"] / "students"
        files_before = {path for path in students_root.rglob("*") if path.is_file()} if students_root.exists() else set()
        with patch.object(backend.db.session, "commit", side_effect=SQLAlchemyError("database unavailable")):
            response = self.create_with_files()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(backend.Student.query.count(), 1)
        files_after = {path for path in students_root.rglob("*") if path.is_file()} if students_root.exists() else set()
        self.assertEqual(files_after, files_before)

    def test_multipart_create_removes_earlier_files_when_a_later_storage_write_fails(self):
        students_root = backend.app.config["UPLOAD_ROOT"] / "students"
        files_before = {path for path in students_root.rglob("*") if path.is_file()} if students_root.exists() else set()
        original_save = backend.save_upload_locally

        def fail_marks_card(upload, student_id, file_type, extension):
            if file_type == "marks-card":
                raise PermissionError("read only")
            return original_save(upload, student_id, file_type, extension)

        with patch.object(backend, "save_upload_locally", side_effect=fail_marks_card):
            response = self.create_with_files()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(backend.Student.query.count(), 1)
        files_after = {path for path in students_root.rglob("*") if path.is_file()} if students_root.exists() else set()
        self.assertEqual(files_after, files_before)

    def test_unauthenticated_student_file_requests_return_401(self):
        anonymous = backend.app.test_client()
        for response in (
            anonymous.post(
                f"/api/students/{self.student_id}/files/profile",
                data={"file": (io.BytesIO(self.image_jpeg()), "photo.jpg")},
            ),
            anonymous.get(f"/api/students/{self.student_id}/files"),
            anonymous.get(f"/api/students/{self.student_id}/files/profile/url"),
            anonymous.get(f"/api/students/{self.student_id}/files/profile/content"),
            anonymous.delete(f"/api/students/{self.student_id}/files/profile"),
        ):
            self.assertEqual(response.status_code, 401)

    def test_upload_retrieve_and_delete_all_file_types(self):
        uploads = [
            ("profile", "profile.jpg", self.image_jpeg(), "profile"),
            ("marks-card", "marks.png", self.image_png(), "marks-card"),
            ("marks-card", "marks.pdf", self.marks_pdf(), "marks-card"),
            ("video", "student.mp4", self.video_mp4(), "video"),
        ]
        for file_type, filename, payload, prefix in uploads:
            with self.subTest(file_type=file_type):
                response = self.upload(file_type, filename, payload)
                self.assertEqual(response.status_code, 201)
                storage_key = getattr(backend.db.session.get(backend.Student, self.student_id), {
                    "profile": "profile_image_key",
                    "marks-card": "marks_card_key",
                    "video": "video_key",
                }[file_type])
                self.assertTrue(storage_key.startswith(f"students/{self.student_id}/{prefix}/"))
                self.assertRegex(storage_key.rsplit("/", 1)[-1], r"^[0-9a-f]{32}\.")
                disk_path = Path(backend.app.config["UPLOAD_ROOT"], *storage_key.split("/"))
                self.assertTrue(disk_path.is_file())
                self.assertEqual(disk_path.read_bytes(), payload)
                metadata_row = backend.db.session.get(backend.StudentFile, self.student_id)
                self.assertEqual(getattr(metadata_row, {
                    "profile": "profile_image_key",
                    "marks-card": "marks_card_key",
                    "video": "video_key",
                }[file_type]), storage_key)

                files = self.client.get(f"/api/students/{self.student_id}/files").get_json()["data"]
                self.assertTrue(files[file_type]["available"])
                self.assertNotIn("key", files[file_type])
                url_response = self.client.get(f"/api/students/{self.student_id}/files/{file_type}/url")
                self.assertEqual(url_response.status_code, 200)
                content_url = url_response.get_json()["data"]["url"]
                self.assertEqual(content_url, f"/api/students/{self.student_id}/files/{file_type}/content")
                retrieved = self.client.get(content_url)
                self.assertEqual(retrieved.status_code, 200)
                self.assertEqual(retrieved.data, payload)
                retrieved.close()
                download = self.client.get(f"/api/students/{self.student_id}/files/{file_type}/url?download=true")
                download_response = self.client.get(download.get_json()["data"]["url"])
                self.assertEqual(download_response.status_code, 200)
                self.assertIn("attachment", download_response.headers["Content-Disposition"])
                download_response.close()

                deleted = self.client.delete(
                    f"/api/students/{self.student_id}/files/{file_type}",
                    headers={"X-CSRF-Token": self.csrf_token},
                )
                self.assertEqual(deleted.status_code, 200)
                self.assertFalse(disk_path.exists())
                self.assertIsNone(getattr(backend.db.session.get(backend.Student, self.student_id), {
                    "profile": "profile_image_key",
                    "marks-card": "marks_card_key",
                    "video": "video_key",
                }[file_type]))

    def test_marks_card_accepts_a_valid_pdf(self):
        response = self.upload("marks-card", "marks-card.pdf", self.marks_pdf())
        self.assertEqual(response.status_code, 201)
        stored_key = backend.db.session.get(backend.Student, self.student_id).marks_card_key
        self.assertTrue(stored_key.endswith(".pdf"))
        disk_path = Path(backend.app.config["UPLOAD_ROOT"], *stored_key.split("/"))
        self.assertTrue(disk_path.is_file())
        metadata = self.client.get(f"/api/students/{self.student_id}/files").get_json()["data"]["marks-card"]
        self.assertTrue(metadata["available"])
        self.assertEqual(metadata["content_type"], "application/pdf")
        pdf_response = self.client.get(f"/api/students/{self.student_id}/files/marks-card/content")
        self.assertEqual(pdf_response.mimetype, "application/pdf")
        pdf_response.close()

    def test_replacement_uploads_new_key_before_removing_old_object(self):
        cases = [
            ("profile", "first.jpg", self.image_jpeg(), "replacement.png", self.image_png()),
            ("marks-card", "first.png", self.image_png(), "replacement.jpg", self.image_jpeg()),
            ("video", "first.mp4", self.video_mp4(), "replacement.mp4", self.video_mp4() + b"new"),
        ]
        for file_type, old_name, old_body, new_name, new_body in cases:
            with self.subTest(file_type=file_type):
                self.assertEqual(self.upload(file_type, old_name, old_body).status_code, 201)
                student = backend.db.session.get(backend.Student, self.student_id)
                key_field = {"profile": "profile_image_key", "marks-card": "marks_card_key", "video": "video_key"}[file_type]
                old_key = getattr(student, key_field)
                old_path = Path(backend.app.config["UPLOAD_ROOT"], *old_key.split("/"))
                self.assertTrue(old_path.is_file())
                self.assertEqual(self.upload(file_type, new_name, new_body).status_code, 200)
                self.assertFalse(old_path.exists())
                new_key = getattr(backend.db.session.get(backend.Student, self.student_id), key_field)
                self.assertNotEqual(old_key, new_key)
                new_path = Path(backend.app.config["UPLOAD_ROOT"], *new_key.split("/"))
                self.assertEqual(new_path.read_bytes(), new_body)
                metadata = self.client.get(f"/api/students/{self.student_id}/files").get_json()["data"][file_type]
                self.assertEqual(metadata["filename"], new_name)

    def test_invalid_oversized_and_missing_student_files(self):
        self.assertEqual(self.upload("profile", "not-image.gif", self.image_png()).status_code, 400)
        self.assertEqual(self.upload("profile", "not-image.pdf", self.marks_pdf()).status_code, 400)
        self.assertEqual(self.upload("marks-card", "not-image.jpg", b"not image data").status_code, 400)

        backend.app.config["MAX_IMAGE_UPLOAD_BYTES"] = 10
        oversized = self.upload("profile", "large.png", self.image_png())
        backend.app.config["MAX_IMAGE_UPLOAD_BYTES"] = 64
        self.assertEqual(oversized.status_code, 400)
        self.assertIn("too large", oversized.get_json()["message"])

        backend.app.config["MAX_VIDEO_UPLOAD_BYTES"] = 12
        oversized_video = self.upload("video", "large.mp4", self.video_mp4())
        backend.app.config["MAX_VIDEO_UPLOAD_BYTES"] = 128
        self.assertEqual(oversized_video.status_code, 400)
        self.assertIn("too large", oversized_video.get_json()["message"])

        missing_id = self.student_id + 1000
        response = self.client.post(
            f"/api/students/{missing_id}/files/profile",
            data={"file": (io.BytesIO(self.image_png()), "photo.png")},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(f"/api/students/{missing_id}/files").status_code, 404)

    def test_new_local_upload_is_removed_when_metadata_commit_fails(self):
        with patch.object(backend.db.session, "commit", side_effect=SQLAlchemyError("database unavailable")):
            response = self.upload("profile", "photo.jpg", self.image_jpeg())
        self.assertEqual(response.status_code, 500)
        profile_dir = Path(backend.app.config["UPLOAD_ROOT"], "students", str(self.student_id), "profile")
        self.assertEqual(list(profile_dir.glob("*")), [])

    def test_local_storage_write_failure_returns_clear_service_error(self):
        with patch.object(backend, "save_upload_locally", side_effect=PermissionError("read only")):
            response = self.upload("profile", "photo.jpg", self.image_jpeg())
        self.assertEqual(response.status_code, 503)
        self.assertIn("not writable", response.get_json()["message"])


if __name__ == "__main__":
    unittest.main()
