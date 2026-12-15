from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.ai.contracts import AICreditsRequired
from app.infrastructure.ai.service import AIService, create_ai_service
from app.infrastructure.ai.tasks import AITask
from app.infrastructure.ai.tracking import Metrics, current_review
from app.modules.seo.ai_review import PROMPT_ID, audit_prompt, review_audit
from app.modules.seo.checks import FindingDraft
from app.modules.seo.crawl.discovery import CrawledPage, crawl_website
from app.modules.seo.crawl.fetcher import SafeFetcher
from app.modules.seo.crawl.google import google_evidence
from app.modules.seo.crawl.lab import measure
from app.modules.seo.crawl.url_policy import allowed_hosts
from app.modules.seo.essentials import IDS, Row, evaluate
from app.modules.seo.models import AuditedPage, AuditRun, Finding
from app.modules.seo.repository import AuditRepository
from app.modules.websites.models import Website
from app.prompts.registry import PROMPT_REGISTRY

logger = logging.getLogger(__name__)


async def process_next(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    fetcher_factory: type[SafeFetcher] = SafeFetcher,
    ai_service: AIService | None = None,
) -> bool:
    async with factory.begin() as session:
        claimed = await AuditRepository(session).claim_next()
    if claimed is None:
        if AITask.SEO_FIX_RECOMMENDATIONS.value in settings.ai_enabled_tasks:
            return await _process_pending_ai(factory, settings, ai_service)
        return False
    run, website = claimed
    try:
        fetcher = fetcher_factory(
            allowed_hosts(website.hostname),
            timeout=settings.seo_audit_timeout_seconds,
            max_bytes=settings.seo_audit_max_response_bytes,
            delay_seconds=settings.seo_audit_request_delay_seconds,
        )
        await _process_run(factory, run, website, fetcher, settings, ai_service)
    except Exception:
        logger.exception("SEO audit %s failed", run.id)
        async with factory.begin() as session:
            current = await session.get(AuditRun, run.id)
            if current is not None:
                current.status = "failed"
                current.failure_reason = "The audit could not be completed"
                current.finished_at = datetime.now(UTC)
    return True


async def _process_pending_ai(
    factory: async_sessionmaker[AsyncSession], settings: Settings, ai_service: AIService | None
) -> bool:
    async with factory.begin() as session:
        run_id = await AuditRepository(session).claim_pending_ai()
    if run_id is None:
        return False

    try:
        async with factory() as session:
            run = await session.get(AuditRun, run_id)
            assert run is not None
            pages, _ = await AuditRepository(session).detail(run)
        rows = [r for r in (run.technical or {}).get("checks", []) if r["id"] in IDS]
        await _save_review(
            factory,
            settings,
            ai_service,
            run_id,
            rows,
            {page.requested_url: page.id for page in pages},
            recovery=True,
        )
    except Exception:
        logger.exception("Could not restore audit %s", run_id)
        async with factory.begin() as session:
            current = await session.get(AuditRun, run_id)
            if current is not None and current.ai_status == "reviewing":
                current.ai_status = "failed"
    return True


AI_RULES = ("ai_recommendation", "ai_opportunity")


async def _save_review(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    service: AIService | None,
    run_id: UUID,
    rows: list[Row],
    page_ids: dict[str, UUID],
    *,
    recovery: bool = False,
) -> None:
    metrics: Metrics = {
        "prompt_id": PROMPT_ID,
        "prompt_version": PROMPT_REGISTRY[PROMPT_ID].version,
        "pages": len(page_ids),
        "started_at": datetime.now(UTC).isoformat(),
        "input_tokens": None,
        "output_tokens": None,
    }
    token = current_review.set(metrics)
    start = perf_counter()
    drafts: list[FindingDraft] = []
    try:
        metrics["enabled_checks"] = len(audit_prompt().checks)
        drafts = await review_audit(service or create_ai_service(settings), rows)
        status = "completed"
    except AICreditsRequired:
        status = "credits_required"
    except Exception as exc:
        status = "failed"
        metrics["error"] = type(exc).__name__
        logger.warning("Technical review failed for %s (%s)", run_id, type(exc).__name__)
    finally:
        current_review.reset(token)
    metrics.update(
        status=status,
        duration_ms=round((perf_counter() - start) * 1000),
        fixes=sum(d.rule_id == "ai_recommendation" for d in drafts),
        opportunities=sum(d.rule_id == "ai_opportunity" for d in drafts),
    )
    async with factory.begin() as session:
        current = await session.get(AuditRun, run_id, with_for_update=True)
        if current is None or (recovery and current.ai_status != "reviewing"):
            return
        if status == "completed":
            await session.execute(
                delete(Finding).where(Finding.run_id == run_id, Finding.rule_id.in_(AI_RULES))
            )
            for draft in drafts:
                session.add(_finding(run_id, page_ids.get(draft.url), draft))
        current.ai_reviews = [*(current.ai_reviews or []), metrics]
        current.ai_status = status
        if not recovery:
            current.status = "completed"
            current.finished_at = datetime.now(UTC)


async def _process_run(
    factory: async_sessionmaker[AsyncSession],
    run: AuditRun,
    website: Website,
    fetcher: SafeFetcher,
    settings: Settings,
    ai_service: AIService | None,
) -> None:
    crawled: list[CrawledPage] = []
    page_ids: dict[str, UUID] = {}
    known_urls: set[str] = set()
    async for result in crawl_website(
        website, fetcher, max_pages=run.max_pages, known_urls=known_urls
    ):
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
            page_ids[result.requested_url] = page.id
            current = await session.get(AuditRun, run.id)
            assert current is not None
            current.pages_crawled += 1
    checked = sum(page.status_code is not None for page in crawled)
    coverage = {
        "known": len(known_urls),
        "checked": checked,
        "unchecked": len(known_urls) - checked,
    }
    async with factory.begin() as session:
        current = await session.get(AuditRun, run.id)
        assert current is not None
        current.technical = {"coverage": coverage}
    try:
        async with asyncio.timeout(420):
            await measure(crawled, fetcher, settings)
    except Exception as exc:
        logger.warning("Browser or resource sampling failed: %s", type(exc).__name__)
    try:
        async with asyncio.timeout(120):
            await google_evidence(crawled, settings, website.id, website.origin)
    except Exception as exc:
        logger.warning("Google evidence unavailable: %s", type(exc).__name__)
    rows = evaluate(crawled)
    async with factory.begin() as session:
        current = await session.get(AuditRun, run.id)
        assert current is not None
        current.technical = {"checks": rows, "coverage": coverage}

    if AITask.SEO_FIX_RECOMMENDATIONS.value in settings.ai_enabled_tasks:
        await _save_review(factory, settings, ai_service, run.id, rows, page_ids)
        return

    async with factory.begin() as session:
        current = await session.get(AuditRun, run.id)
        assert current is not None
        current.ai_status = "disabled"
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
