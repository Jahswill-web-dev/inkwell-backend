"""Track AI review state on SEO audit runs.

Revision ID: 20261214_0024
Revises: 20261214_0023
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261214_0024"
down_revision: str | None = "20261214_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "seo_audit_runs",
        sa.Column("ai_status", sa.String(20), server_default="disabled", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("seo_audit_runs", "ai_status")
