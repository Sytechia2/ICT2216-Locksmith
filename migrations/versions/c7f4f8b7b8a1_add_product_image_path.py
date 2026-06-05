"""add product image path

Revision ID: c7f4f8b7b8a1
Revises: a3e44c8b8ea2
Create Date: 2026-06-04 17:05:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c7f4f8b7b8a1"
down_revision = "a3e44c8b8ea2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.add_column(sa.Column("image_path", sa.String(length=255), nullable=True))


def downgrade():
    with op.batch_alter_table("products", schema=None) as batch_op:
        batch_op.drop_column("image_path")
