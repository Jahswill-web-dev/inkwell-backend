"""Store per-run technical evidence and coverage."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261215_0026"
down_revision = "20261215_0025"


def upgrade() -> None:
    op.add_column("seo_audit_runs", sa.Column("technical", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("seo_audit_runs", "technical")
