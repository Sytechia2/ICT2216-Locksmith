"""add booking order id

Revision ID: a9b0c1d2e3f4
Revises: f8a9b0c1d2e3
Create Date: 2026-06-18 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "a9b0c1d2e3f4"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("bookings")}
    indexes = {index["name"] for index in inspector.get_indexes("bookings")}

    with op.batch_alter_table("bookings", schema=None) as batch_op:
        if "order_id" not in columns:
            batch_op.add_column(sa.Column("order_id", sa.String(length=36), nullable=True))
        if "ix_bookings_order_id" not in indexes:
            batch_op.create_index(batch_op.f("ix_bookings_order_id"), ["order_id"], unique=False)


def downgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("bookings")}
    indexes = {index["name"] for index in inspector.get_indexes("bookings")}

    with op.batch_alter_table("bookings", schema=None) as batch_op:
        if "ix_bookings_order_id" in indexes:
            batch_op.drop_index(batch_op.f("ix_bookings_order_id"))
        if "order_id" in columns:
            batch_op.drop_column("order_id")
