"""link tickets to orders or bookings

Revision ID: f2a3b4c5d6e7
Revises: c3d4e5f6a7b8
Create Date: 2026-06-20 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "f2a3b4c5d6e7"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.add_column(sa.Column("order_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("booking_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key("fk_tickets_order_id_orders", "orders", ["order_id"], ["id"])
        batch_op.create_foreign_key("fk_tickets_booking_id_bookings", "bookings", ["booking_id"], ["id"])
        batch_op.create_index(batch_op.f("ix_tickets_order_id"), ["order_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_tickets_booking_id"), ["booking_id"], unique=False)


def downgrade():
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tickets_booking_id"))
        batch_op.drop_index(batch_op.f("ix_tickets_order_id"))
        batch_op.drop_constraint("fk_tickets_booking_id_bookings", type_="foreignkey")
        batch_op.drop_constraint("fk_tickets_order_id_orders", type_="foreignkey")
        batch_op.drop_column("booking_id")
        batch_op.drop_column("order_id")
