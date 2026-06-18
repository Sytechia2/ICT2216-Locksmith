"""add job logs and job cancellation requests (W6-10)

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-06-17 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_logs",
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("author_id", sa.String(length=36), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("job_logs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_job_logs_author_id"), ["author_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_job_logs_job_id"), ["job_id"], unique=False)
        batch_op.create_index("ix_job_logs_job_created", ["job_id", "created_at"], unique=False)

    op.create_table(
        "job_cancellation_requests",
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("technician_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("reviewed_by_id", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.ForeignKeyConstraint(["reviewed_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["technician_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("job_cancellation_requests", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_job_cancellation_requests_job_id"), ["job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_job_cancellation_requests_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_job_cancellation_requests_technician_id"), ["technician_id"], unique=False)
        batch_op.create_index("ix_job_cancellation_requests_job_status", ["job_id", "status"], unique=False)


def downgrade():
    with op.batch_alter_table("job_cancellation_requests", schema=None) as batch_op:
        batch_op.drop_index("ix_job_cancellation_requests_job_status")
        batch_op.drop_index(batch_op.f("ix_job_cancellation_requests_technician_id"))
        batch_op.drop_index(batch_op.f("ix_job_cancellation_requests_status"))
        batch_op.drop_index(batch_op.f("ix_job_cancellation_requests_job_id"))
    op.drop_table("job_cancellation_requests")

    with op.batch_alter_table("job_logs", schema=None) as batch_op:
        batch_op.drop_index("ix_job_logs_job_created")
        batch_op.drop_index(batch_op.f("ix_job_logs_job_id"))
        batch_op.drop_index(batch_op.f("ix_job_logs_author_id"))
    op.drop_table("job_logs")
