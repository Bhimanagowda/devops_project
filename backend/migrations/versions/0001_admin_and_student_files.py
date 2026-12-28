"""Add administrator accounts and student file metadata.

Revision ID: 0001_admin_files
Revises:
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_admin_files"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admins",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=150), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("session_version", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username", name="uq_admins_username"),
    )
    op.create_table(
        "student_files",
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("profile_image_key", sa.String(length=512), nullable=True),
        sa.Column("profile_image_filename", sa.String(length=255), nullable=True),
        sa.Column("profile_image_content_type", sa.String(length=100), nullable=True),
        sa.Column("profile_image_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("marks_card_key", sa.String(length=512), nullable=True),
        sa.Column("marks_card_filename", sa.String(length=255), nullable=True),
        sa.Column("marks_card_content_type", sa.String(length=100), nullable=True),
        sa.Column("marks_card_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("video_key", sa.String(length=512), nullable=True),
        sa.Column("video_filename", sa.String(length=255), nullable=True),
        sa.Column("video_content_type", sa.String(length=100), nullable=True),
        sa.Column("video_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("student_id"),
    )


def downgrade():
    op.drop_table("student_files")
    op.drop_table("admins")
