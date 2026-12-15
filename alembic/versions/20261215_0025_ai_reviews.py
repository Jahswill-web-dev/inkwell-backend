"""Preserve technical review execution history, including empty reviews."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261215_0025"
down_revision = "20261214_0024"


def upgrade() -> None:
    op.add_column("seo_audit_runs", sa.Column("ai_reviews", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("seo_audit_runs", "ai_reviews")
