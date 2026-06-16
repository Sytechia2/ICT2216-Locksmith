"""add inventory management

Revision ID: c2f4a6b8d9e0
Revises: b8c1e2f3a4d5
Create Date: 2026-06-16 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c2f4a6b8d9e0"
down_revision = "b8c1e2f3a4d5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inventory_requests",
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("technician_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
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
    with op.batch_alter_table("inventory_requests", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_inventory_requests_job_id"), ["job_id"], unique=False)
        batch_op.create_index("ix_inventory_requests_job_status", ["job_id", "status"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_requests_status"), ["status"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_requests_technician_id"), ["technician_id"], unique=False)
        batch_op.create_index("ix_inventory_requests_technician_status", ["technician_id", "status"], unique=False)

    op.create_table(
        "inventory_request_items",
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("quantity_requested", sa.Integer(), nullable=False),
        sa.Column("quantity_fulfilled", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["request_id"], ["inventory_requests.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("inventory_request_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_inventory_request_items_product_id"), ["product_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_request_items_request_id"), ["request_id"], unique=False)
        batch_op.create_index("ix_inventory_request_items_request_product", ["request_id", "product_id"], unique=False)

    op.create_table(
        "inventory_movements",
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("quantity_delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=80), nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("inventory_request_id", sa.String(length=36), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["inventory_request_id"], ["inventory_requests.id"]),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("inventory_movements", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_inventory_movements_actor_id"), ["actor_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_movements_job_id"), ["job_id"], unique=False)
        batch_op.create_index("ix_inventory_movements_product_created", ["product_id", "created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_movements_product_id"), ["product_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_inventory_movements_reason"), ["reason"], unique=False)
        batch_op.create_index("ix_inventory_movements_request", ["inventory_request_id"], unique=False)


def downgrade():
    with op.batch_alter_table("inventory_movements", schema=None) as batch_op:
        batch_op.drop_index("ix_inventory_movements_request")
        batch_op.drop_index(batch_op.f("ix_inventory_movements_reason"))
        batch_op.drop_index(batch_op.f("ix_inventory_movements_product_id"))
        batch_op.drop_index("ix_inventory_movements_product_created")
        batch_op.drop_index(batch_op.f("ix_inventory_movements_job_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_movements_actor_id"))
    op.drop_table("inventory_movements")

    with op.batch_alter_table("inventory_request_items", schema=None) as batch_op:
        batch_op.drop_index("ix_inventory_request_items_request_product")
        batch_op.drop_index(batch_op.f("ix_inventory_request_items_request_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_request_items_product_id"))
    op.drop_table("inventory_request_items")

    with op.batch_alter_table("inventory_requests", schema=None) as batch_op:
        batch_op.drop_index("ix_inventory_requests_technician_status")
        batch_op.drop_index(batch_op.f("ix_inventory_requests_technician_id"))
        batch_op.drop_index(batch_op.f("ix_inventory_requests_status"))
        batch_op.drop_index("ix_inventory_requests_job_status")
        batch_op.drop_index(batch_op.f("ix_inventory_requests_job_id"))
    op.drop_table("inventory_requests")
