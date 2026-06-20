"""add staff flag, invite token, and step-up totp counter to users

Revision ID: c3d4e5f6a7b8
Revises: b1c2d3e4f5a6
Create Date: 2026-06-20 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c3d4e5f6a7b8"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("is_staff", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column("last_totp_counter", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("invite_token_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("invite_token_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.create_index(
            batch_op.f("ix_users_invite_token_hash"), ["invite_token_hash"], unique=False
        )

    # Backfill: existing Admin/Technician accounts are staff.
    op.execute("UPDATE users SET is_staff = true WHERE role IN ('Admin', 'Technician')")

    # Drop the server-side default now that rows are populated; the app layer
    # supplies the Python-side default going forward.
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("is_staff", server_default=None)


def downgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_users_invite_token_hash"))
        batch_op.drop_column("invite_token_expires_at")
        batch_op.drop_column("invite_token_hash")
        batch_op.drop_column("last_totp_counter")
        batch_op.drop_column("is_staff")
