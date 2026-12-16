from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class SearchConnection(Base, TimestampMixin):
    __tablename__ = "seo_search_connections"
    website_id: Mapped[UUID] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), primary_key=True
    )
    property_url: Mapped[str] = mapped_column(Text)
    encrypted_token: Mapped[str] = mapped_column(Text)


class ResearchUsage(Base):
    __tablename__ = "seo_research_usage"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    requests: Mapped[int]


class AuditRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "seo_audit_runs"
    __table_args__ = (Index("ix_seo_audit_runs_website_created", "website_id", "created_at"),)

    website_id: Mapped[UUID] = mapped_column(
        ForeignKey("websites.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    pages_crawled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_status: Mapped[str] = mapped_column(String(20), nullable=False, default="disabled")
    technical: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ai_reviews: Mapped[list[dict[str, str | int | None]] | None] = mapped_column(JSONB)

    @property
    def coverage(self) -> dict[str, int] | None:
        return (self.technical or {}).get("coverage")

    @property
    def ai_prompt_version(self) -> str | None:
        if self.ai_reviews:
            return str(self.ai_reviews[-1]["prompt_version"])
        return None

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(String(300))


class AuditedPage(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "seo_audited_pages"
    __table_args__ = (Index("ix_seo_audited_pages_run", "run_id"),)

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("seo_audit_runs.id", ondelete="CASCADE"), nullable=False
    )
    requested_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    final_url: Mapped[str | None] = mapped_column(String(2048))
    status_code: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(300))
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    canonical: Mapped[str | None] = mapped_column(String(2048))
    robots_directive: Mapped[str | None] = mapped_column(String(500))
    h1_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    redirect_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discovered_from: Mapped[str | None] = mapped_column(String(2048))
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Finding(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "seo_findings"
    __table_args__ = (Index("ix_seo_findings_run", "run_id"),)

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("seo_audit_runs.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("seo_audited_pages.id", ondelete="CASCADE")
    )
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    evidence: Mapped[dict[str, str | int | None]] = mapped_column(JSONB, nullable=False)
