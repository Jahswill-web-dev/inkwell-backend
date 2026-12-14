"""Create website and SEO audit records.

Revision ID: 20261214_0023
Revises: 20261124_0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261214_0023"
down_revision: str | None = "20261124_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "websites",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("origin", sa.String(2048), nullable=False),
        sa.Column("hostname", sa.String(253), nullable=False),
        sa.Column(
            "verification_status", sa.String(24), server_default="unverified", nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "origin", name="uq_websites_workspace_origin"),
    )
    op.create_index("ix_websites_workspace_id", "websites", ["workspace_id"])
    op.create_table(
        "seo_audit_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "website_id",
            sa.Uuid(),
            sa.ForeignKey("websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("pages_crawled", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("failure_reason", sa.String(300)),
    )
    op.create_index(
        "ix_seo_audit_runs_website_created", "seo_audit_runs", ["website_id", "created_at"]
    )
    op.create_table(
        "seo_audited_pages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("seo_audit_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("requested_url", sa.String(2048), nullable=False),
        sa.Column("final_url", sa.String(2048)),
        sa.Column("status_code", sa.Integer()),
        sa.Column("error", sa.String(300)),
        sa.Column("title", sa.Text()),
        sa.Column("description", sa.Text()),
        sa.Column("canonical", sa.String(2048)),
        sa.Column("robots_directive", sa.String(500)),
        sa.Column("h1_count", sa.Integer(), nullable=False),
        sa.Column("redirect_count", sa.Integer(), nullable=False),
        sa.Column("discovered_from", sa.String(2048)),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_seo_audited_pages_run", "seo_audited_pages", ["run_id"])
    op.create_table(
        "seo_findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("seo_audit_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("page_id", sa.Uuid(), sa.ForeignKey("seo_audited_pages.id", ondelete="CASCADE")),
        sa.Column("rule_id", sa.String(80), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_seo_findings_run", "seo_findings", ["run_id"])


def downgrade() -> None:
    op.drop_table("seo_findings")
    op.drop_table("seo_audited_pages")
    op.drop_table("seo_audit_runs")
    op.drop_table("websites")
