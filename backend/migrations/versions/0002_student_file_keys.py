"""Add student file key columns to existing student rows.

Revision ID: 0002_student_file_keys
Revises: 0001_admin_files
Create Date: 2026-12-24
"""
from alembic import op


revision = "0002_student_file_keys"
down_revision = "0001_admin_files"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE public.students ADD COLUMN IF NOT EXISTS profile_image_key VARCHAR(512)")
    op.execute("ALTER TABLE public.students ADD COLUMN IF NOT EXISTS marks_card_key VARCHAR(512)")
    op.execute("ALTER TABLE public.students ADD COLUMN IF NOT EXISTS video_key VARCHAR(512)")


def downgrade():
    # The columns may have existed before this revision; preserve their values on downgrade.
    pass
