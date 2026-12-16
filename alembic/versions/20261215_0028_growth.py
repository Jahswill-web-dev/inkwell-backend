"""On-demand SEO Growth Agent runs."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261215_0028"
down_revision = "20261215_0027"


def upgrade() -> None:
    op.create_table(
        "seo_growth_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "website_id",
            sa.Uuid(),
            sa.ForeignKey("websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("options", JSONB(), nullable=False),
        sa.Column("report", JSONB()),
        sa.Column("error", sa.String(300)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "uq_growth_active",
        "seo_growth_runs",
        ["website_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','running')"),
    )
    op.create_index("ix_growth_site_time", "seo_growth_runs", ["website_id", "created_at"])


def downgrade() -> None:
    op.drop_table("seo_growth_runs")
