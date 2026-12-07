import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Computed

load_dotenv()

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

CORS(app)
db = SQLAlchemy(app)


class Student(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    student_name = db.Column(db.String(150), nullable=False)
    class_name = db.Column(db.String(50), nullable=False)
    subject1_mark = db.Column(db.Integer, nullable=False)
    subject2_mark = db.Column(db.Integer, nullable=False)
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
        return {
            "id": self.id,
            "student_name": self.student_name,
            "class_name": self.class_name,
            "subject1_mark": self.subject1_mark,
            "subject2_mark": self.subject2_mark,
            "result": self.result,
        }


def validate_student_data(data, partial=False):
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
def get_students():
    students = Student.query.order_by(Student.id).all()
    return jsonify({
        "success": True,
        "message": "Students retrieved successfully",
        "data": [student.to_dict() for student in students]
    }), 200


@app.get("/api/students/<int:student_id>")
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
def create_student():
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
    except Exception:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to create student"}), 500


@app.put("/api/students/<int:student_id>")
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
    except Exception:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to update student"}), 500


@app.delete("/api/students/<int:student_id>")
def delete_student(student_id):
    student = db.session.get(Student, student_id)
    if student is None:
        return jsonify({"success": False, "message": "Student not found"}), 404

    try:
        db.session.delete(student)
        db.session.commit()
        return jsonify({"success": True, "message": "Student deleted successfully"}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"success": False, "message": "Unable to delete student"}), 500


if __name__ == "__main__":
    app.run(debug=True)