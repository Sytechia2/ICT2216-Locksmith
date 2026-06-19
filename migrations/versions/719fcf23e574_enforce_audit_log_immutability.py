"""enforce_audit_log_immutability

Revision ID: 719fcf23e574
Revises: a9b0c1d2e3f4
Create Date: 2026-06-19 10:58:55.879706

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '719fcf23e574'
down_revision = 'd6e7f8a9b0c1'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Audit logs are immutable';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER audit_log_immutability
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS audit_log_immutability ON audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_mutation();")
