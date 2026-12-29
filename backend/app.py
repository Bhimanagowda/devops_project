import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path, PurePosixPath

import click
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, request, send_file, session, url_for
from flask_cors import CORS
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Computed
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from storage import S3Storage, StorageError

load_dotenv()

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)


app = Flask(__name__)
secret_key = os.environ.get("SECRET_KEY", "").strip()
if not secret_key:
    raise RuntimeError("SECRET_KEY must be set before starting the application")

app.config["SECRET_KEY"] = secret_key
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "false").strip().lower() in {"1", "true", "yes", "on"}
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=int(os.environ.get("SESSION_LIFETIME_HOURS", "12")))
app.config["MAX_IMAGE_UPLOAD_BYTES"] = int(os.environ.get("MAX_IMAGE_UPLOAD_BYTES", 8 * 1024 * 1024))
app.config["MAX_VIDEO_UPLOAD_BYTES"] = int(os.environ.get("MAX_VIDEO_UPLOAD_BYTES", 100 * 1024 * 1024))
app.config["MAX_CONTENT_LENGTH"] = (
    app.config["MAX_VIDEO_UPLOAD_BYTES"]
    + (2 * app.config["MAX_IMAGE_UPLOAD_BYTES"])
    + 1024 * 1024
)
app.config["UPLOAD_ROOT"] = Path(
    os.environ.get("UPLOAD_DIR", str(Path(app.root_path) / "uploads"))
).expanduser().resolve()
app.config["AWS_S3_BUCKET"] = os.environ.get("AWS_S3_BUCKET", "").strip()
app.config["AWS_REGION"] = os.environ.get("AWS_REGION", "").strip()
app.config["S3_PRESIGNED_URL_TTL"] = 300
app.config["S3_PREFER_REMOTE"] = os.environ.get("S3_PREFER_REMOTE", "false").strip().lower() in {"1", "true", "yes", "on"}

allowed_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", "http://localhost:4200").split(",")
    if origin.strip()
]
CORS(app, origins=allowed_origins, supports_credentials=True, allow_headers=["Content-Type", "X-CSRF-Token"])
db = SQLAlchemy(app)
migrate = Migrate(app, db, compare_type=True)


def current_admin():
    admin_id = session.get("admin_id")
    if not admin_id:
        return None
    admin = db.session.get(Admin, admin_id)
    if admin is None or session.get("session_version") != admin.session_version:
        session.clear()
        return None
    return admin


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_admin() is None:
            return jsonify({"success": False, "message": "Administrator authentication required"}), 401
        return view(*args, **kwargs)

    return wrapped


@app.before_request
def protect_cookie_authenticated_requests():
    if not request.path.startswith("/api/") or request.method in {"GET", "HEAD", "OPTIONS"}:
        return None

    if request.path == "/api/auth/login":
        expected_token = session.get("csrf_token")
    else:
        if current_admin() is None:
            return jsonify({"success": False, "message": "Administrator authentication required"}), 401
        expected_token = session.get("csrf_token")

    supplied_token = request.headers.get("X-CSRF-Token", "")
    if not expected_token or not secrets.compare_digest(expected_token, supplied_token):
        return jsonify({"success": False, "message": "CSRF validation failed; reload the page and try again"}), 403
    return None


@app.errorhandler(413)
def upload_too_large(_error):
    return jsonify({"success": False, "message": "Upload is larger than the server request limit"}), 413


@app.errorhandler(SQLAlchemyError)
def database_unavailable(error):
    db.session.rollback()
    logger.error("Database request failed (%s)", type(error).__name__)
    return jsonify({"success": False, "message": "The student database is temporarily unavailable"}), 503


class Student(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    student_name = db.Column(db.String(150), nullable=False)
    class_name = db.Column(db.String(50), nullable=False)
    subject1_mark = db.Column(db.Integer, nullable=False)
    subject2_mark = db.Column(db.Integer, nullable=False)
    # Object keys remain on the student row for API compatibility. StudentFile stores metadata.
    profile_image_key = db.Column(db.String(512))
    marks_card_key = db.Column(db.String(512))
    video_key = db.Column(db.String(512))
    result = db.Column(
        db.String(10),
        Computed("""
            CASE
                WHEN subject1_mark >= 35 AND subject2_mark >= 35 THEN 'Pass'
                ELSE 'Fail'
            END
        """, persisted=True)
    )

    def to_dict(self):
        file_urls = {
            "profile_image_url": url_for("serve_student_file", student_id=self.id, file_type="profile")
            if self.profile_image_key else None,
            "marks_card_url": url_for("serve_student_file", student_id=self.id, file_type="marks-card")
            if self.marks_card_key else None,
            "video_url": url_for("serve_student_file", student_id=self.id, file_type="video")
            if self.video_key else None,
        }
        return {
            "id": self.id,
            "student_name": self.student_name,
            "class_name": self.class_name,
            "subject1_mark": self.subject1_mark,
            "subject2_mark": self.subject2_mark,
            "result": self.result,
            **file_urls,
        }


class Admin(db.Model):
    __tablename__ = "admins"
    __table_args__ = (db.UniqueConstraint("username", name="uq_admins_username"),)

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=db.func.now(),
    )
    # Incrementing this invalidates all signed cookies issued before logout.
    session_version = db.Column(db.Integer, nullable=False, default=0, server_default="0")


class StudentFile(db.Model):
    __tablename__ = "student_files"

    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.id", ondelete="CASCADE"),
        primary_key=True,
    )
    profile_image_key = db.Column(db.String(512))
    profile_image_filename = db.Column(db.String(255))
    profile_image_content_type = db.Column(db.String(100))
    profile_image_size_bytes = db.Column(db.BigInteger)
    marks_card_key = db.Column(db.String(512))
    marks_card_filename = db.Column(db.String(255))
    marks_card_content_type = db.Column(db.String(100))
    marks_card_size_bytes = db.Column(db.BigInteger)
    video_key = db.Column(db.String(512))
    video_filename = db.Column(db.String(255))
    video_content_type = db.Column(db.String(100))
    video_size_bytes = db.Column(db.BigInteger)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=db.func.now(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        server_default=db.func.now(),
    )


@app.get("/api/auth/csrf")
def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return jsonify({"success": True, "message": "CSRF token ready", "data": {"csrf_token": token}}), 200


@app.post("/api/auth/login")
def login_admin():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    admin = Admin.query.filter_by(username=username).first() if username else None
    if not admin or not isinstance(password, str) or not check_password_hash(admin.password_hash, password):
        return jsonify({"success": False, "message": "Invalid username or password"}), 401

    session.clear()
    session.permanent = True
    session["admin_id"] = admin.id
    session["session_version"] = admin.session_version
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({
        "success": True,
        "message": "Signed in successfully",
        "data": {"id": admin.id, "username": admin.username, "csrf_token": session["csrf_token"]},
    }), 200


@app.post("/api/auth/logout")
@admin_required
def logout_admin():
    admin = current_admin()
    admin.session_version += 1
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        session.clear()
        return jsonify({"success": False, "message": "Session ended locally; server session invalidation failed"}), 500
    session.clear()
    return jsonify({"success": True, "message": "Signed out successfully", "data": None}), 200


@app.get("/api/auth/me")
@admin_required
def current_admin_session():
    admin = current_admin()
    return jsonify({
        "success": True,
        "message": "Administrator session is active",
        "data": {"id": admin.id, "username": admin.username, "csrf_token": session.get("csrf_token")},
    }), 200


@app.cli.command("create-admin")
def create_admin_command():
    """Create an administrator using hidden terminal password prompts."""
    username = click.prompt("Administrator username").strip()
    if not username:
        raise click.ClickException("Username cannot be empty")
    if Admin.query.filter_by(username=username).first():
        raise click.ClickException("An administrator with that username already exists")
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if len(password) < 12:
        raise click.ClickException("Use a password with at least 12 characters")
    admin = Admin(username=username, password_hash=generate_password_hash(password))
    db.session.add(admin)
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.exception("Unable to create administrator")
        raise click.ClickException("Could not save administrator") from exc
    click.echo("Administrator created")


def validate_student_data(data, partial=False):
    if not isinstance(data, dict):
        return "Request body must be a JSON object"
    required = ["student_name", "class_name", "subject1_mark", "subject2_mark"]

    if not partial:
        missing = [field for field in required if field not in data]
        if missing:
            return f"Missing fields: {', '.join(missing)}"

    for field in ("student_name", "class_name"):
        if field in data and not str(data[field]).strip():
            return f"{field} cannot be empty"

    for field in ("subject1_mark", "subject2_mark"):
        if field in data:
            mark = data[field]
            if not isinstance(mark, int) or isinstance(mark, bool) or not 0 <= mark <= 100:
                return f"{field} must be a whole number from 0 to 100"

    return None


@app.get("/api/students")
@admin_required
def get_students():
    students = Student.query.order_by(Student.id).all()
    return jsonify({
        "success": True,
        "message": "Students retrieved successfully",
        "data": [student.to_dict() for student in students]
    }), 200


@app.get("/api/students/<int:student_id>")
@admin_required
def get_student(student_id):
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404

    return jsonify({
        "success": True,
        "message": "Student retrieved successfully",
        "data": student.to_dict()
    }), 200


@app.post("/api/students")
@admin_required
def create_student():
    if request.mimetype == "multipart/form-data":
        data = request.form.to_dict()
        for field in ("subject1_mark", "subject2_mark"):
            raw_mark = data.get(field, "").strip()
            if raw_mark and raw_mark.lstrip("+-").isdigit():
                data[field] = int(raw_mark)
        error = validate_student_data(data)
        if error:
            return jsonify({"success": False, "message": error}), 400

        uploads = {
            "profile": request.files.get("profile_image"),
            "marks-card": request.files.get("marks_card"),
            "video": request.files.get("student_video"),
        }
        missing_files = [file_type for file_type, upload in uploads.items() if upload is None or not upload.filename]
        if missing_files:
            labels = {"profile": "profile image", "marks-card": "marks card", "video": "student video"}
            return jsonify({
                "success": False,
                "message": f"Required files are missing: {', '.join(labels[file_type] for file_type in missing_files)}",
            }), 400

        details_by_type = {}
        for file_type, upload in uploads.items():
            details, error = get_upload_details(upload, file_type)
            if error:
                return jsonify({"success": False, "message": f"{file_type}: {error}"}), 400
            # A marks card is an image on the add form. The separate legacy file
            # endpoint continues to accept PDFs for existing student records.
            if file_type == "marks-card" and details["content_type"] not in {"image/jpeg", "image/png"}:
                return jsonify({"success": False, "message": "The marks card must be a JPG, JPEG, or PNG image"}), 400
            details_by_type[file_type] = details

        student = Student(
            student_name=data["student_name"].strip(),
            class_name=data["class_name"].strip(),
            subject1_mark=data["subject1_mark"],
            subject2_mark=data["subject2_mark"],
        )
        saved_keys = []
        try:
            db.session.add(student)
            db.session.flush()
            student_files = StudentFile(student_id=student.id)
            db.session.add(student_files)
            storage = get_s3_storage()
            for file_type, upload in uploads.items():
                spec = FILE_TYPES[file_type]
                details = details_by_type[file_type]
                object_key = make_object_key(student.id, file_type, details["extension"])
                saved_keys.append((file_type, object_key))
                storage.upload(upload.stream, object_key, details["content_type"], details["size_bytes"])
                setattr(student, spec["student_key_field"], object_key)
                setattr(student_files, spec["key_field"], object_key)
                setattr(student_files, spec["filename_field"], details["filename"])
                setattr(student_files, spec["content_type_field"], details["content_type"])
                setattr(student_files, spec["size_field"], details["size_bytes"])
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            cleanup_s3_objects(student.id, saved_keys)
            logger.exception("Student creation transaction failed")
            return jsonify({"success": False, "message": "Unable to save the student and uploaded files"}), 500
        except StorageError as storage_error:
            db.session.rollback()
            cleanup_s3_objects(student.id, saved_keys)
            logger.error("Student S3 upload failed (%s)", type(storage_error).__name__)
            return jsonify({"success": False, "message": "Student file storage is temporarily unavailable"}), 503
        except ValueError:
            db.session.rollback()
            cleanup_s3_objects(student.id, saved_keys)
            logger.exception("Student S3 object key validation failed")
            return jsonify({"success": False, "message": "Unable to create a safe student file key"}), 500

        return jsonify({
            "success": True,
            "message": "Student created successfully with all three files",
            "data": student.to_dict(),
        }), 201

    # Keep the existing JSON POST contract available for current API clients.
    data = request.get_json(silent=True) or {}
    error = validate_student_data(data)
    if error:
        return jsonify({"success": False, "message": error}), 400

    try:
        student = Student(
            student_name=data["student_name"].strip(),
            class_name=data["class_name"].strip(),
            subject1_mark=data["subject1_mark"],
            subject2_mark=data["subject2_mark"],
        )
        db.session.add(student)
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Student created successfully",
            "data": student.to_dict()
        }), 201
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to create student"}), 500


@app.put("/api/students/<int:student_id>")
@admin_required
def update_student(student_id):
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404

    data = request.get_json(silent=True) or {}
    error = validate_student_data(data, partial=True)
    if error:
        return jsonify({"success": False, "message": error}), 400

    try:
        for field in ("student_name", "class_name", "subject1_mark", "subject2_mark"):
            if field in data:
                value = data[field]
                setattr(student, field, value.strip() if field in ("student_name", "class_name") else value)

        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Student updated successfully",
            "data": student.to_dict()
        }), 200
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to update student"}), 500


FILE_TYPES = {
    "profile": {
        "prefix": "profile",
        "student_key_field": "profile_image_key",
        "key_field": "profile_image_key",
        "filename_field": "profile_image_filename",
        "content_type_field": "profile_image_content_type",
        "size_field": "profile_image_size_bytes",
        "extensions": {"jpg", "jpeg", "png"},
    },
    "marks-card": {
        "prefix": "marks-card",
        "student_key_field": "marks_card_key",
        "key_field": "marks_card_key",
        "filename_field": "marks_card_filename",
        "content_type_field": "marks_card_content_type",
        "size_field": "marks_card_size_bytes",
        "extensions": {"jpg", "jpeg", "png", "pdf"},
    },
    "video": {
        "prefix": "video",
        "student_key_field": "video_key",
        "key_field": "video_key",
        "filename_field": "video_filename",
        "content_type_field": "video_content_type",
        "size_field": "video_size_bytes",
        "extensions": {"mp4"},
    },
}


def sniff_content_type(header):
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    ftyp_offset = header.find(b"ftyp")
    if 4 <= ftyp_offset <= 32:
        return "video/mp4"
    return None


def get_upload_details(upload, file_type):
    spec = FILE_TYPES[file_type]
    filename = secure_filename(upload.filename or "")
    if not filename:
        return None, "A filename is required"

    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in spec["extensions"]:
        return None, "Unsupported file extension"

    try:
        upload.stream.seek(0, os.SEEK_END)
        size_bytes = upload.stream.tell()
        upload.stream.seek(0)
        header = upload.stream.read(64)
        upload.stream.seek(0)
    except (AttributeError, OSError):
        return None, "Unable to read uploaded file"

    size_limit = app.config["MAX_VIDEO_UPLOAD_BYTES"] if file_type == "video" else app.config["MAX_IMAGE_UPLOAD_BYTES"]
    if size_bytes <= 0:
        return None, "The uploaded file is empty"
    if size_bytes > size_limit:
        limit_mb = size_limit // (1024 * 1024)
        return None, f"File is too large; the limit is {limit_mb} MB"

    actual_content_type = sniff_content_type(header)
    if actual_content_type is None:
        return None, "Unsupported or invalid file content"
    declared_content_type = (upload.mimetype or "").lower()
    if declared_content_type and declared_content_type not in {actual_content_type, "application/octet-stream"}:
        return None, "Uploaded MIME type does not match the file content"
    if file_type == "video" and actual_content_type != "video/mp4":
        return None, "The video must contain MP4 file content"
    if file_type == "profile" and actual_content_type not in {"image/jpeg", "image/png"}:
        return None, "The profile image must contain JPG, JPEG, or PNG file content"
    if file_type == "marks-card" and actual_content_type not in {"image/jpeg", "image/png", "application/pdf"}:
        return None, "The marks card must contain JPG, JPEG, PNG, or PDF file content"
    if (extension in {"jpg", "jpeg"} and actual_content_type != "image/jpeg") or (
        extension == "png" and actual_content_type != "image/png"
    ) or (extension == "pdf" and actual_content_type != "application/pdf") or (
        extension == "mp4" and actual_content_type != "video/mp4"
    ):
        return None, "File extension does not match its content"

    return {
        "filename": filename[:255],
        "extension": extension,
        "content_type": actual_content_type,
        "size_bytes": size_bytes,
    }, None


def local_file_path(student_id, file_type, relative_key):
    if not relative_key:
        return None
    spec = FILE_TYPES.get(file_type)
    parts = PurePosixPath(relative_key).parts
    if (
        spec is None
        or len(parts) != 4
        or parts[0] != "students"
        or parts[1] != str(student_id)
        or parts[2] != spec["prefix"]
        or not parts[3]
        or secure_filename(parts[3]) != parts[3]
    ):
        return None

    root = Path(app.config["UPLOAD_ROOT"]).resolve()
    candidate = root.joinpath(*parts).resolve()
    return candidate if candidate.is_relative_to(root) else None


def make_object_key(student_id, file_type, extension):
    spec = FILE_TYPES[file_type]
    object_key = f"students/{student_id}/{spec['prefix']}/{uuid.uuid4().hex}.{extension}"
    if local_file_path(student_id, file_type, object_key) is None:
        raise ValueError("Generated an invalid student file object key")
    return object_key


def valid_object_key(student_id, file_type, object_key):
    # The same strict key shape is used for S3 and legacy local uploads.
    return local_file_path(student_id, file_type, object_key) is not None


def get_s3_storage():
    return S3Storage(
        app.config.get("AWS_S3_BUCKET"),
        app.config.get("AWS_REGION"),
        client=app.config.get("S3_CLIENT"),
    )


def delete_s3_object(student_id, file_type, object_key):
    if not object_key:
        return True
    if not valid_object_key(student_id, file_type, object_key):
        logger.error("Refusing to delete invalid S3 key for student %s (%s)", student_id, file_type)
        return False
    try:
        get_s3_storage().delete(object_key)
        return True
    except StorageError as error:
        logger.error(
            "S3 student file cleanup failed for student %s key %s (%s)",
            student_id,
            object_key,
            type(error).__name__,
        )
        return False


def cleanup_s3_objects(student_id, file_keys):
    for file_type, object_key in file_keys:
        delete_s3_object(student_id, file_type, object_key)


def legacy_local_file_path(student_id, file_type, object_key):
    if app.config.get("S3_PREFER_REMOTE"):
        return None
    path = local_file_path(student_id, file_type, object_key)
    return path if path is not None and path.is_file() else None


def file_metadata(student_file, file_type, student=None):
    spec = FILE_TYPES[file_type]
    key = getattr(student, spec["student_key_field"], None) if student else None
    if student is None:
        key = getattr(student_file, spec["key_field"], None) if student_file else None
    return {
        "available": bool(key),
        "filename": getattr(student_file, spec["filename_field"], None) if key else None,
        "content_type": getattr(student_file, spec["content_type_field"], None) if key else None,
        "size_bytes": getattr(student_file, spec["size_field"], None) if key else None,
    }


def upload_student_file(student_id, file_type):
    try:
        student = db.session.get(Student, student_id)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not load student before file upload")
        return jsonify({"success": False, "message": "Student database is temporarily unavailable"}), 503
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404
    upload = request.files.get("file")
    if upload is None:
        return jsonify({"success": False, "message": "A file is required"}), 400
    details, error = get_upload_details(upload, file_type)
    if error:
        return jsonify({"success": False, "message": error}), 400

    spec = FILE_TYPES[file_type]
    object_key = make_object_key(student_id, file_type, details["extension"])
    saved_key = (file_type, object_key)
    try:
        storage = get_s3_storage()
        storage.upload(upload.stream, object_key, details["content_type"], details["size_bytes"])
    except StorageError as error:
        delete_s3_object(student_id, file_type, object_key)
        logger.error("Student S3 upload failed (%s)", type(error).__name__)
        return jsonify({"success": False, "message": "Student file storage is temporarily unavailable"}), 503
    except ValueError:
        logger.exception("S3 object key validation failed")
        return jsonify({"success": False, "message": "Unable to create a safe student file key"}), 500

    try:
        student_file = db.session.get(StudentFile, student_id)
    except SQLAlchemyError:
        db.session.rollback()
        cleanup_s3_objects(student_id, [saved_key])
        logger.exception("Could not load student file metadata after S3 upload")
        return jsonify({"success": False, "message": "Student file metadata is temporarily unavailable"}), 503
    if student_file is None:
        student_file = StudentFile(student_id=student_id)
        db.session.add(student_file)
    old_key = getattr(student, spec["student_key_field"])
    setattr(student, spec["student_key_field"], object_key)
    setattr(student_file, spec["key_field"], object_key)
    setattr(student_file, spec["filename_field"], details["filename"])
    setattr(student_file, spec["content_type_field"], details["content_type"])
    setattr(student_file, spec["size_field"], details["size_bytes"])
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        cleanup_s3_objects(student_id, [saved_key])
        logger.exception("Student file metadata transaction failed")
        return jsonify({"success": False, "message": "Unable to save student file metadata"}), 500

    cleanup_pending = bool(old_key) and not delete_s3_object(student_id, file_type, old_key)

    return jsonify({
        "success": True,
        "message": "File uploaded successfully" if not cleanup_pending else "File replaced; previous S3 object cleanup failed",
        "data": {"file_type": file_type, **file_metadata(student_file, file_type, student)},
    }), 200 if old_key else 201


def delete_student(student_id):
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404

    file_keys = [
        (file_type, getattr(student, spec["student_key_field"]))
        for file_type, spec in FILE_TYPES.items()
        if getattr(student, spec["student_key_field"])
    ]
    try:
        db.session.delete(student)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to delete student"}), 500

    cleanup_pending = False
    for file_type, key in file_keys:
        if not delete_s3_object(student_id, file_type, key):
            cleanup_pending = True
    message = "Student deleted successfully"
    if cleanup_pending:
        message += "; one or more S3 objects could not be removed and were logged for cleanup"
    return jsonify({"success": True, "message": message}), 200


@app.delete("/api/students/<int:student_id>")
@admin_required
def delete_student_route(student_id):
    return delete_student(student_id)


@app.post("/api/students/<int:student_id>/files/profile")
@admin_required
def upload_profile_image(student_id):
    return upload_student_file(student_id, "profile")


@app.post("/api/students/<int:student_id>/files/marks-card")
@admin_required
def upload_marks_card(student_id):
    return upload_student_file(student_id, "marks-card")


@app.post("/api/students/<int:student_id>/files/video")
@admin_required
def upload_video(student_id):
    return upload_student_file(student_id, "video")


@app.get("/api/students/<int:student_id>/files")
@admin_required
def get_student_files(student_id):
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404
    student_file = db.session.get(StudentFile, student_id)
    return jsonify({
        "success": True,
        "message": "Student files retrieved successfully",
        "data": {
            file_type: file_metadata(student_file, file_type, student)
            for file_type in FILE_TYPES
        },
    }), 200


@app.get("/api/students/<int:student_id>/files/<file_type>/url")
@admin_required
def get_student_file_url(student_id, file_type):
    spec = FILE_TYPES.get(file_type)
    if spec is None:
        return jsonify({"success": False, "message": "Unsupported file type"}), 400
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404
    object_key = getattr(student, spec["student_key_field"])
    if not object_key:
        return jsonify({"success": False, "message": "File not found"}), 404
    download = request.args.get("download", "false").lower() == "true"
    if not valid_object_key(student_id, file_type, object_key):
        return jsonify({"success": False, "message": "Stored file key is invalid"}), 404

    local_path = legacy_local_file_path(student_id, file_type, object_key)
    if local_path is not None:
        url = url_for(
            "serve_student_file",
            student_id=student_id,
            file_type=file_type,
            download="true" if download else None,
        )
        expires_in = 0
    else:
        student_file = db.session.get(StudentFile, student_id)
        filename = getattr(student_file, spec["filename_field"], None) if student_file else None
        content_type = getattr(student_file, spec["content_type_field"], None) if student_file else None
        try:
            storage = get_s3_storage()
            expires_in = app.config["S3_PRESIGNED_URL_TTL"]
            url = storage.presigned_get_url(
                object_key,
                content_type,
                filename,
                download=download,
                expires_in=expires_in,
            )
        except StorageError as error:
            logger.error("Could not create S3 file URL (%s)", type(error).__name__)
            return jsonify({"success": False, "message": "Student file storage is temporarily unavailable"}), 503
    return jsonify({
        "success": True,
        "message": "Student file link created",
        "data": {"url": url, "expires_in": expires_in},
    }), 200


@app.get("/api/students/<int:student_id>/files/<file_type>/content")
@admin_required
def serve_student_file(student_id, file_type):
    spec = FILE_TYPES.get(file_type)
    if spec is None:
        return jsonify({"success": False, "message": "Unsupported file type"}), 400
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404
    object_key = getattr(student, spec["student_key_field"])
    if not object_key or not valid_object_key(student_id, file_type, object_key):
        return jsonify({"success": False, "message": "Uploaded file is not available"}), 404

    student_file = db.session.get(StudentFile, student_id)
    content_type = getattr(student_file, spec["content_type_field"], None) if student_file else None
    filename = getattr(student_file, spec["filename_field"], None) if student_file else None
    download = request.args.get("download", "false").lower() == "true"
    local_path = legacy_local_file_path(student_id, file_type, object_key)
    if local_path is not None:
        try:
            response = send_file(
                local_path,
                mimetype=content_type,
                as_attachment=download,
                download_name=filename or local_path.name,
                conditional=True,
                max_age=0,
            )
        except OSError:
            logger.exception("Could not read a legacy local student file")
            return jsonify({"success": False, "message": "Could not read the uploaded file"}), 503
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    try:
        url = get_s3_storage().presigned_get_url(
            object_key,
            content_type,
            filename,
            download=download,
            expires_in=app.config["S3_PRESIGNED_URL_TTL"],
        )
    except StorageError as error:
        logger.error("Could not create S3 file redirect (%s)", type(error).__name__)
        return jsonify({"success": False, "message": "Student file storage is temporarily unavailable"}), 503
    return redirect(url, code=302)


@app.delete("/api/students/<int:student_id>/files/<file_type>")
@admin_required
def delete_student_file(student_id, file_type):
    spec = FILE_TYPES.get(file_type)
    if spec is None:
        return jsonify({"success": False, "message": "Unsupported file type"}), 400
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404
    student_file = db.session.get(StudentFile, student_id)
    old_key = getattr(student, spec["student_key_field"])
    if not old_key:
        return jsonify({"success": False, "message": "File not found"}), 404
    setattr(student, spec["student_key_field"], None)
    if student_file is not None:
        setattr(student_file, spec["key_field"], None)
        setattr(student_file, spec["filename_field"], None)
        setattr(student_file, spec["content_type_field"], None)
        setattr(student_file, spec["size_field"], None)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to delete file metadata"}), 500

    cleanup_succeeded = delete_s3_object(student_id, file_type, old_key)
    message = "File deleted successfully" if cleanup_succeeded else "File metadata removed; S3 cleanup failure was logged"
    return jsonify({"success": True, "message": message, "data": None}), 200
if __name__ == "__main__":
    app.run()
