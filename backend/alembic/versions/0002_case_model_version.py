"""Schema evolution example: record which ML model + profile version produced an assessment.

Revision ID: 0002
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # IF NOT EXISTS: 0001 materialises current metadata on fresh databases; existing databases
    # created before this revision get the column here. Both paths converge on the same schema.
    op.execute("ALTER TABLE cases ADD COLUMN IF NOT EXISTS ml_model_version VARCHAR(64)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_cases_tenant_status ON cases (tenant_id, status)")


def downgrade() -> None:
    op.drop_index("ix_cases_tenant_status", "cases")
    op.drop_column("cases", "ml_model_version")
