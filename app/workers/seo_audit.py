from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.seo.checks import FindingDraft, check_duplicates, check_page
from app.modules.seo.crawl.discovery import CrawledPage, crawl_website
from app.modules.seo.crawl.fetcher import SafeFetcher
from app.modules.seo.crawl.url_policy import allowed_hosts
from app.modules.seo.models import AuditedPage, AuditRun, Finding
from app.modules.seo.repository import AuditRepository
from app.modules.websites.models import Website

logger = logging.getLogger(__name__)


async def process_next(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    fetcher_factory: type[SafeFetcher] = SafeFetcher,
) -> bool:
    async with factory.begin() as session:
        claimed = await AuditRepository(session).claim_next()
    if claimed is None:
        return False
    run, website = claimed
    try:
        fetcher = fetcher_factory(
            allowed_hosts(website.hostname),
            timeout=settings.seo_audit_timeout_seconds,
            max_bytes=settings.seo_audit_max_response_bytes,
            delay_seconds=settings.seo_audit_request_delay_seconds,
        )
        await _process_run(factory, run, website, fetcher)
    except Exception:
        logger.exception("SEO audit %s failed", run.id)
        async with factory.begin() as session:
            current = await session.get(AuditRun, run.id)
            if current is not None:
                current.status = "failed"
                current.failure_reason = "The audit could not be completed"
                current.finished_at = datetime.now(UTC)
    return True


async def _process_run(
    factory: async_sessionmaker[AsyncSession],
    run: AuditRun,
    website: Website,
    fetcher: SafeFetcher,
) -> None:
    crawled: list[CrawledPage] = []
    page_ids: dict[str, UUID] = {}
    async for result in crawl_website(website, fetcher, max_pages=run.max_pages):
        crawled.append(result)
        parsed = result.parsed
        async with factory.begin() as session:
            page = AuditedPage(
                run_id=run.id,
                requested_url=result.requested_url,
                final_url=result.final_url,
                status_code=result.status_code,
                error=result.error,
                title=parsed.title if parsed else None,
                description=parsed.description if parsed else None,
                canonical=parsed.canonical if parsed else None,
                robots_directive=parsed.robots_directive if parsed else None,
                h1_count=parsed.h1_count if parsed else 0,
                redirect_count=result.redirect_count,
                discovered_from=result.discovered_from,
            )
            session.add(page)
            await session.flush()
            page_ids[result.final_url or result.requested_url] = page.id
            for draft in check_page(result):
                session.add(_finding(run.id, page.id, draft))
            current = await session.get(AuditRun, run.id)
            assert current is not None
            current.pages_crawled += 1
    async with factory.begin() as session:
        for draft in check_duplicates(crawled):
            session.add(_finding(run.id, page_ids.get(draft.url), draft))
        current = await session.get(AuditRun, run.id)
        assert current is not None
        current.status = "completed"
        current.finished_at = datetime.now(UTC)


def _finding(run_id: UUID, page_id: UUID | None, draft: FindingDraft) -> Finding:
    return Finding(
        run_id=run_id,
        page_id=page_id,
        rule_id=draft.rule_id,
        severity=draft.severity,
        url=draft.url,
        message=draft.message,
        evidence=draft.evidence,
    )
