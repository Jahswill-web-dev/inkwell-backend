"""Store per-site Google authorizations and bound daily paid research calls."""

import sqlalchemy as sa

from alembic import op

revision = "20261215_0027"
down_revision = "20261215_0026"


def upgrade() -> None:
    op.create_table(
        "seo_search_connections",
        sa.Column(
            "website_id",
            sa.Uuid(),
            sa.ForeignKey("websites.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("property_url", sa.Text(), nullable=False),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "seo_research_usage",
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("requests", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("seo_research_usage")
    op.drop_table("seo_search_connections")
