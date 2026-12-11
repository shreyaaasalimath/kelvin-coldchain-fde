"""Initial schema, app role, row-level security.

Revision ID: 0001
"""
from alembic import op
from sqlalchemy import text

from kelvin.models import TENANT_TABLES, Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Snapshot note: 0001 materialises the model metadata as of this revision. Later schema
# changes are expressed as explicit operations (see 0002) so history stays reproducible.


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    # Role kelvin_app is created by infra/db/bootstrap.sql (DBA step), not by migrations.
    bind.execute(text("GRANT USAGE ON SCHEMA public TO kelvin_app"))
    bind.execute(text("GRANT SELECT ON tenants TO kelvin_app"))
    for t in TENANT_TABLES:
        bind.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO kelvin_app"))
        # ENABLE (not FORCE): the owner role (migrations/platform jobs) bypasses; kelvin_app never does.
        bind.execute(text(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY"))
        bind.execute(text(
            f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = current_setting('app.tenant_id', true)) "
            f"WITH CHECK (tenant_id = current_setting('app.tenant_id', true))"))
    bind.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO kelvin_app"))
    # audit_events is append-only for the app role
    bind.execute(text("REVOKE UPDATE, DELETE ON audit_events FROM kelvin_app"))
    bind.execute(text("REVOKE UPDATE, DELETE ON budget_ledger FROM kelvin_app"))


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
