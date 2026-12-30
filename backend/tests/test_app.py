import io
import os
import secrets
import sys
import unittest
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

from sqlalchemy import event

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", secrets.token_urlsafe(32))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as backend  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402
from storage import S3Storage, StorageError, _client_for_region  # noqa: E402


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.events = []
        self.put_count = 0
        self.fail_put_number = None
        self.fail_delete = False
        self.fail_presign = False
        self.presign_requests = []

    def put_object(self, Bucket, Key, Body, ContentLength, ContentType, ServerSideEncryption):
        self.put_count += 1
        self.events.append(("put", Key))
        if self.fail_put_number == self.put_count:
            raise StorageError("mock S3 upload failure")
        Body.seek(0)
        self.objects[(Bucket, Key)] = {
            "body": Body.read(),
            "content_type": ContentType,
            "size": ContentLength,
            "encryption": ServerSideEncryption,
        }
        Body.seek(0)
        return {"ETag": '"test"'}

    def delete_object(self, Bucket, Key):
        self.events.append(("delete", Key))
        if self.fail_delete:
            raise StorageError("mock S3 delete failure")
        self.objects.pop((Bucket, Key), None)
        return {}

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        self.events.append(("presign", Params["Key"]))
        if self.fail_presign:
            raise StorageError("mock presigning failure")
        self.presign_requests.append((ClientMethod, Params, ExpiresIn))
        return (
            f"https://s3.ap-south-2.amazonaws.com/{Params['Bucket']}/{quote(Params['Key'])}"
            f"?X-Amz-Expires={ExpiresIn}&signature=test"
        )


class StudentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        backend.app.config.update(
            TESTING=True,
            MAX_IMAGE_UPLOAD_BYTES=64,
            MAX_VIDEO_UPLOAD_BYTES=128,
            S3_PRESIGNED_URL_TTL=300,
        )

    def setUp(self):
        self.upload_root = Path(__file__).resolve().parents[1] / "uploads" / ".tests"
        self.upload_root.mkdir(parents=True, exist_ok=True)
        self.created_local_files = []
        self.fake_s3 = FakeS3Client()
        backend.app.config.update(
            UPLOAD_ROOT=self.upload_root,
            AWS_S3_BUCKET="test-private-student-files",
            AWS_REGION="ap-south-2",
            S3_PREFER_REMOTE=False,
            S3_CLIENT=self.fake_s3,
        )
        self.app_context = backend.app.app_context()
        self.app_context.push()
        engine = backend.db.engine
        if engine.dialect.name == "sqlite" and not getattr(engine, "_test_fk_listener_added", False):
            def enable_sqlite_foreign_keys(connection, _record):
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            event.listen(engine, "connect", enable_sqlite_foreign_keys)
            engine._test_fk_listener_added = True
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
        return self.client.post(
            f"/api/students/{self.student_id}/files/{file_type}",
            data={"file": (io.BytesIO(payload), filename)},
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": self.csrf_token},
        )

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
        return self.client.post(
            "/api/students",
            data=payload,
            headers={"X-CSRF-Token": self.csrf_token},
        )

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
        deleted = self.client.delete(
            f"/api/students/{student_id}", headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(deleted.status_code, 200)

    def test_multipart_create_uploads_all_files_to_s3_and_keeps_api_contract(self):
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
                self.assertRegex(key, rf"^students/{created.id}/{file_type}/[0-9a-f]{{32}}\.")
                self.assertEqual(self.fake_s3.objects[("test-private-student-files", key)]["body"], content)
                self.assertEqual(getattr(metadata, key_field), key)
                self.assertEqual(result[url_field], f"/api/students/{created.id}/files/{file_type}/content")
                url_response = self.client.get(f"/api/students/{created.id}/files/{file_type}/url")
                self.assertEqual(url_response.status_code, 200)
                self.assertEqual(url_response.get_json()["data"]["expires_in"], 300)
                self.assertIn("X-Amz-Expires=300", url_response.get_json()["data"]["url"])
                served = self.client.get(result[url_field])
                self.assertEqual(served.status_code, 302)
                self.assertIn("signature=test", served.headers["Location"])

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

    def test_multipart_create_rolls_back_student_and_s3_objects_when_database_commit_fails(self):
        objects_before = dict(self.fake_s3.objects)
        with patch.object(backend.db.session, "commit", side_effect=SQLAlchemyError("database unavailable")):
            response = self.create_with_files()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(backend.Student.query.count(), 1)
        self.assertEqual(self.fake_s3.objects, objects_before)

    def test_multipart_create_cleans_prior_uploads_when_a_later_s3_write_fails(self):
        self.fake_s3.fail_put_number = 2
        response = self.create_with_files()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(backend.Student.query.count(), 1)
        self.assertEqual(self.fake_s3.objects, {})
        self.assertEqual([event[0] for event in self.fake_s3.events], ["put", "put", "delete", "delete"])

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
            ("profile", "profile.jpg", self.image_jpeg()),
            ("marks-card", "marks.png", self.image_png()),
            ("marks-card", "marks.pdf", self.marks_pdf()),
            ("video", "student.mp4", self.video_mp4()),
        ]
        key_fields = {"profile": "profile_image_key", "marks-card": "marks_card_key", "video": "video_key"}
        for file_type, filename, payload in uploads:
            with self.subTest(file_type=file_type, filename=filename):
                response = self.upload(file_type, filename, payload)
                self.assertEqual(response.status_code, 201)
                student = backend.db.session.get(backend.Student, self.student_id)
                storage_key = getattr(student, key_fields[file_type])
                self.assertTrue(storage_key.startswith(f"students/{self.student_id}/{file_type}/"))
                self.assertEqual(self.fake_s3.objects[("test-private-student-files", storage_key)]["body"], payload)

                metadata_row = backend.db.session.get(backend.StudentFile, self.student_id)
                self.assertEqual(getattr(metadata_row, key_fields[file_type]), storage_key)
                files = self.client.get(f"/api/students/{self.student_id}/files").get_json()["data"]
                self.assertTrue(files[file_type]["available"])
                self.assertNotIn("key", files[file_type])
                self.assertEqual(files[file_type]["filename"], filename)

                url_response = self.client.get(f"/api/students/{self.student_id}/files/{file_type}/url")
                self.assertEqual(url_response.status_code, 200)
                content_url = url_response.get_json()["data"]["url"]
                self.assertTrue(content_url.startswith("https://s3.ap-south-2.amazonaws.com/"))
                self.assertEqual(url_response.get_json()["data"]["expires_in"], 300)
                download = self.client.get(f"/api/students/{self.student_id}/files/{file_type}/url?download=true")
                self.assertEqual(download.status_code, 200)
                self.assertIn("attachment", self.fake_s3.presign_requests[-1][1]["ResponseContentDisposition"])

                deleted = self.client.delete(
                    f"/api/students/{self.student_id}/files/{file_type}",
                    headers={"X-CSRF-Token": self.csrf_token},
                )
                self.assertEqual(deleted.status_code, 200)
                self.assertNotIn(("test-private-student-files", storage_key), self.fake_s3.objects)
                self.assertIsNone(getattr(backend.db.session.get(backend.Student, self.student_id), key_fields[file_type]))

    def test_replacement_uploads_new_object_commits_metadata_then_deletes_old_s3_object(self):
        first = self.upload("profile", "first.jpg", self.image_jpeg())
        self.assertEqual(first.status_code, 201)
        student = backend.db.session.get(backend.Student, self.student_id)
        old_key = student.profile_image_key
        self.assertIn(("test-private-student-files", old_key), self.fake_s3.objects)
        self.fake_s3.events.clear()

        original_commit = backend.db.session.commit

        def observed_commit():
            self.fake_s3.events.append(("commit", "metadata"))
            return original_commit()

        with patch.object(backend.db.session, "commit", side_effect=observed_commit):
            replaced = self.upload("profile", "replacement.png", self.image_png())
        self.assertEqual(replaced.status_code, 200)
        new_key = backend.db.session.get(backend.Student, self.student_id).profile_image_key
        self.assertNotEqual(old_key, new_key)
        self.assertNotIn(("test-private-student-files", old_key), self.fake_s3.objects)
        self.assertEqual(self.fake_s3.objects[("test-private-student-files", new_key)]["body"], self.image_png())
        self.assertEqual([event[0] for event in self.fake_s3.events], ["put", "commit", "delete"])

    def test_replacement_keeps_old_object_when_metadata_commit_fails(self):
        self.assertEqual(self.upload("profile", "first.jpg", self.image_jpeg()).status_code, 201)
        old_key = backend.db.session.get(backend.Student, self.student_id).profile_image_key
        old_object = self.fake_s3.objects[("test-private-student-files", old_key)]
        with patch.object(backend.db.session, "commit", side_effect=SQLAlchemyError("database unavailable")):
            response = self.upload("profile", "replacement.png", self.image_png())
        self.assertEqual(response.status_code, 500)
        self.assertEqual(backend.db.session.get(backend.Student, self.student_id).profile_image_key, old_key)
        self.assertEqual(self.fake_s3.objects, {("test-private-student-files", old_key): old_object})

    def test_marks_card_accepts_a_valid_pdf(self):
        response = self.upload("marks-card", "marks-card.pdf", self.marks_pdf())
        self.assertEqual(response.status_code, 201)
        stored_key = backend.db.session.get(backend.Student, self.student_id).marks_card_key
        self.assertTrue(stored_key.endswith(".pdf"))
        self.assertEqual(self.fake_s3.objects[("test-private-student-files", stored_key)]["body"], self.marks_pdf())
        metadata = self.client.get(f"/api/students/{self.student_id}/files").get_json()["data"]["marks-card"]
        self.assertTrue(metadata["available"])
        self.assertEqual(metadata["content_type"], "application/pdf")
        link = self.client.get(f"/api/students/{self.student_id}/files/marks-card/url")
        self.assertEqual(link.status_code, 200)
        self.assertEqual(self.fake_s3.presign_requests[-1][1]["ResponseContentType"], "application/pdf")

    def test_invalid_oversized_and_missing_student_files(self):
        self.assertEqual(self.upload("profile", "not-image.gif", self.image_png()).status_code, 400)
        self.assertEqual(self.upload("profile", "not-image.pdf", self.marks_pdf()).status_code, 400)
        self.assertEqual(self.upload("marks-card", "not-image.jpg", b"not image data").status_code, 400)
        self.assertEqual(self.upload("profile", "empty.jpg", b"").status_code, 400)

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

    def test_legacy_local_uploads_remain_viewable_and_are_never_deleted_by_application(self):
        object_key = f"students/{self.student_id}/profile/legacy.jpg"
        path = backend.local_file_path(self.student_id, "profile", object_key)
        self.assertIsNotNone(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.image_jpeg())
        self.created_local_files.append(path)
        metadata = backend.StudentFile(
            student_id=self.student_id,
            profile_image_key=object_key,
            profile_image_filename="legacy.jpg",
            profile_image_content_type="image/jpeg",
            profile_image_size_bytes=len(self.image_jpeg()),
        )
        student = backend.db.session.get(backend.Student, self.student_id)
        student.profile_image_key = object_key
        backend.db.session.add(metadata)
        backend.db.session.commit()

        url = self.client.get(f"/api/students/{self.student_id}/files/profile/url").get_json()["data"]
        self.assertEqual(url["expires_in"], 0)
        self.assertEqual(url["url"], f"/api/students/{self.student_id}/files/profile/content")
        content = self.client.get(url["url"])
        self.assertEqual(content.data, self.image_jpeg())
        content.close()

        self.fake_s3.objects[("test-private-student-files", object_key)] = {
            "body": self.image_jpeg(), "content_type": "image/jpeg", "size": len(self.image_jpeg())
        }
        backend.app.config["S3_PREFER_REMOTE"] = True
        migrated_url = self.client.get(f"/api/students/{self.student_id}/files/profile/url").get_json()["data"]
        self.assertEqual(migrated_url["expires_in"], 300)
        self.assertIn("signature=test", migrated_url["url"])
        self.assertTrue(path.exists())
        backend.app.config["S3_PREFER_REMOTE"] = False

        self.assertEqual(self.upload("profile", "new.png", self.image_png()).status_code, 200)
        self.assertTrue(path.exists())
        current_key = backend.db.session.get(backend.Student, self.student_id).profile_image_key
        self.assertNotIn(("test-private-student-files", object_key), self.fake_s3.objects)
        self.assertIn(("test-private-student-files", current_key), self.fake_s3.objects)

    def test_student_delete_removes_s3_objects_but_preserves_legacy_local_uploads(self):
        uploaded = self.upload("profile", "profile.jpg", self.image_jpeg())
        self.assertEqual(uploaded.status_code, 201)
        key = backend.db.session.get(backend.Student, self.student_id).profile_image_key
        response = self.client.delete(
            f"/api/students/{self.student_id}", headers={"X-CSRF-Token": self.csrf_token}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(backend.db.session.get(backend.Student, self.student_id))
        self.assertNotIn(("test-private-student-files", key), self.fake_s3.objects)
        self.assertIsNone(backend.db.session.get(backend.StudentFile, self.student_id))

    def test_s3_delete_failure_is_logged_and_does_not_restore_deleted_student_record(self):
        self.assertEqual(self.upload("profile", "profile.jpg", self.image_jpeg()).status_code, 201)
        self.fake_s3.fail_delete = True
        with self.assertLogs(backend.logger, level="ERROR") as logs:
            response = self.client.delete(
                f"/api/students/{self.student_id}", headers={"X-CSRF-Token": self.csrf_token}
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("cleanup", response.get_json()["message"])
        self.assertIsNone(backend.db.session.get(backend.Student, self.student_id))
        self.assertTrue(any("S3 student file cleanup failed" in line for line in logs.output))

    def test_s3_storage_failures_return_service_errors(self):
        self.fake_s3.fail_put_number = 1
        upload_error = self.upload("profile", "photo.jpg", self.image_jpeg())
        self.assertEqual(upload_error.status_code, 503)

        self.fake_s3.fail_put_number = None
        self.assertEqual(self.upload("profile", "photo.jpg", self.image_jpeg()).status_code, 201)
        self.fake_s3.fail_presign = True
        presign_error = self.client.get(f"/api/students/{self.student_id}/files/profile/url")
        self.assertEqual(presign_error.status_code, 503)


class S3StorageStubberTests(unittest.TestCase):
    def setUp(self):
        # These random values are local test signing inputs only; Stubber intercepts every request.
        import boto3
        from botocore.stub import Stubber

        self.client = boto3.client(
            "s3",
            region_name="ap-south-2",
            endpoint_url="https://s3.ap-south-2.amazonaws.com",
            aws_access_key_id=secrets.token_hex(16),
            aws_secret_access_key=secrets.token_hex(32),
        )
        self.storage = S3Storage("test-private-student-files", "ap-south-2", self.client)
        self.Stubber = Stubber

    def test_upload_uses_s3_put_object_and_preserves_content_metadata(self):
        from botocore.stub import ANY

        payload = b"\x89PNG\r\n\x1a\nimage-data"
        stream = io.BytesIO(payload)
        key = "students/42/profile/unique.png"
        expected = {
            "Bucket": "test-private-student-files",
            "Key": key,
            "Body": ANY,
            "ContentLength": len(payload),
            "ContentType": "image/png",
            "ServerSideEncryption": "AES256",
        }
        with self.Stubber(self.client) as stubber:
            stubber.add_response("put_object", {"ETag": '"stubbed"'}, expected)
            self.storage.upload(stream, key, "image/png", len(payload))
            stubber.assert_no_pending_responses()
        self.assertEqual(stream.tell(), 0)

    def test_presigned_get_url_is_short_lived_and_sets_inline_or_attachment(self):
        url = self.storage.presigned_get_url(
            "students/42/video/unique.mp4", "video/mp4", "intro.mp4", expires_in=300
        )
        self.assertIn("X-Amz-Expires=300", url)
        self.assertIn("/students/42/video/unique.mp4?", url)
        self.assertIn("s3.ap-south-2.amazonaws.com", url)
        download_url = self.storage.presigned_get_url(
            "students/42/video/unique.mp4", "video/mp4", "intro.mp4", download=True, expires_in=300
        )
        self.assertIn("attachment", download_url)

    def test_client_factory_builds_endpoint_from_configured_region_without_credentials(self):
        region = "ca-central-1"
        _client_for_region.cache_clear()
        sentinel = object()
        try:
            with patch("storage.boto3.client", return_value=sentinel) as client_factory:
                client = _client_for_region(region)
        finally:
            _client_for_region.cache_clear()

        self.assertIs(client, sentinel)
        client_factory.assert_called_once_with(
            "s3",
            region_name=region,
            endpoint_url=f"https://s3.{region}.amazonaws.com",
        )

    def test_content_disposition_filename_escapes_quotes_and_backslashes_and_removes_newlines(self):
        class PresignRecorder:
            def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
                self.params = Params
                return "https://example.test/signed"

        recorder = PresignRecorder()
        storage = S3Storage("test-private-student-files", "ap-south-2", recorder)
        cases = (
            ('report "final".png', r'inline; filename="report \"final\".png"'),
            (r"C:\reports\final.png", r'inline; filename="C:\\reports\\final.png"'),
            ("report\r\nInjected: yes.png", 'inline; filename="reportInjected: yes.png"'),
        )
        for filename, expected in cases:
            with self.subTest(filename=filename):
                storage.presigned_get_url("students/42/profile/file.png", "image/png", filename)
                disposition = recorder.params["ResponseContentDisposition"]
                self.assertEqual(disposition, expected)
                self.assertNotIn("\r", disposition)
                self.assertNotIn("\n", disposition)

    def test_content_disposition_uses_fallback_for_empty_sanitized_filename(self):
        class PresignRecorder:
            def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
                self.params = Params
                return "https://example.test/signed"

        recorder = PresignRecorder()
        storage = S3Storage("test-private-student-files", "ap-south-2", recorder)
        storage.presigned_get_url("students/42/profile/file.png", "image/png", " \r\n ")
        self.assertEqual(
            recorder.params["ResponseContentDisposition"],
            'inline; filename="student-file"',
        )

    def test_delete_uses_s3_delete_object(self):
        expected = {"Bucket": "test-private-student-files", "Key": "students/42/profile/unique.png"}
        with self.Stubber(self.client) as stubber:
            stubber.add_response("delete_object", {}, expected)
            self.storage.delete(expected["Key"])
            stubber.assert_no_pending_responses()


if __name__ == "__main__":
    unittest.main()
