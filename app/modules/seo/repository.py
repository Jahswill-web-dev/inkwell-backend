from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.seo.models import AuditedPage, AuditRun, Finding
from app.modules.websites.models import Website


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self, website: Website, max_pages: int, *, ai_enabled: bool = False
    ) -> AuditRun | None:
        await self.session.execute(
            select(Website).where(Website.id == website.id).with_for_update()
        )
        active = await self.session.scalar(
            select(AuditRun.id).where(
                AuditRun.website_id == website.id,
                AuditRun.status.in_(["queued", "running"]),
            )
        )
        if active is not None:
            return None
        run = AuditRun(
            website_id=website.id,
            status="queued",
            max_pages=max_pages,
            pages_crawled=0,
            ai_status="pending" if ai_enabled else "disabled",
        )
        self.session.add(run)
        await self.session.flush()
        await self.session.refresh(run)
        return run

    async def list_for_website(self, website_id: UUID) -> list[AuditRun]:
        result = await self.session.scalars(
            select(AuditRun)
            .where(AuditRun.website_id == website_id)
            .order_by(AuditRun.created_at.desc())
            .limit(50)
        )
        return list(result.all())

    async def get_for_workspace(self, run_id: UUID, workspace_id: UUID) -> AuditRun | None:
        return cast(
            AuditRun | None,
            await self.session.scalar(
                select(AuditRun)
                .join(Website, Website.id == AuditRun.website_id)
                .where(AuditRun.id == run_id, Website.workspace_id == workspace_id)
            ),
        )

    async def detail(self, run: AuditRun) -> tuple[list[AuditedPage], list[Finding]]:
        pages = await self.session.scalars(
            select(AuditedPage).where(AuditedPage.run_id == run.id).order_by(AuditedPage.checked_at)
        )
        findings = await self.session.scalars(
            select(Finding)
            .where(Finding.run_id == run.id)
            .order_by(Finding.severity, Finding.rule_id)
        )
        return list(pages.all()), list(findings.all())

    async def claim_next(self) -> tuple[AuditRun, Website] | None:
        stale_before = datetime.now(UTC) - timedelta(minutes=20)
        run = await self.session.scalar(
            select(AuditRun)
            .where(
                or_(
                    AuditRun.status == "queued",
                    (AuditRun.status == "running") & (AuditRun.updated_at < stale_before),
                )
            )
            .order_by(AuditRun.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        website = await self.session.get(Website, run.website_id)
        if website is None:
            return None
        await self.session.execute(delete(AuditedPage).where(AuditedPage.run_id == run.id))
        run.technical = None
        run.status = "running"
        run.started_at = datetime.now(UTC)
        run.finished_at = None
        run.failure_reason = None
        run.pages_crawled = 0
        if run.ai_status != "disabled":
            run.ai_status = "pending"
        await self.session.flush()
        return run, website

    async def claim_pending_ai(self) -> UUID | None:
        stale_before = datetime.now(UTC) - timedelta(minutes=20)
        run = await self.session.scalar(
            select(AuditRun)
            .where(
                AuditRun.status == "completed",
                or_(
                    AuditRun.ai_status == "pending",
                    (AuditRun.ai_status == "reviewing") & (AuditRun.updated_at < stale_before),
                ),
            )
            .order_by(AuditRun.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        run.ai_status = "reviewing"
        run.updated_at = datetime.now(UTC)
        await self.session.flush()
        return run.id
