"""add user availability preferences

Revision ID: f1c2d3e4a5b6
Revises: a3e44c8b8ea2
Create Date: 2026-06-09 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'f1c2d3e4a5b6'
down_revision = 'a3e44c8b8ea2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('availability_preferences', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('availability_preferences')
