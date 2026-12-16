"""Run one requested analysis. Network access, quotas and timeouts live outside the model."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.infrastructure.ai.contracts import AIError, AITaskDisabled
from app.infrastructure.ai.service import AIService, create_ai_service
from app.infrastructure.ai.tasks import AITask
from app.modules.growth.agent import analyze
from app.modules.growth.models import GrowthRun
from app.modules.growth.schemas import Options, Signal
from app.modules.growth.tools.discovery import Seed, discover
from app.modules.growth.tools.pages import pages_from
from app.modules.growth.tools.search import console, market
from app.modules.seo.crawl.discovery import crawl_website
from app.modules.seo.crawl.fetcher import SafeFetcher
from app.modules.seo.crawl.url_policy import allowed_hosts
from app.modules.seo.models import SearchConnection
from app.modules.seo.search_providers import reserve_research
from app.modules.websites.models import Website

logger = logging.getLogger(__name__)
type Factory = async_sessionmaker[AsyncSession]


async def investigate(
    factory: Factory,
    s: Settings,
    site: Website,
    options: Options,
    service: AIService,
    fetcher: SafeFetcher,
) -> dict[str, Any]:
    crawl = [
        p async for p in crawl_website(site, fetcher, max_pages=min(20, s.seo_audit_max_pages))
    ]
    pages = pages_from(crawl)
    if not pages:
        raise AIError("No accessible, indexable HTML pages were found.")
    notes: list[str] = []
    sources = ["Website crawl"]
    signals: list[Signal] = []
    query_data = None
    research_info = None
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        if options.use_search_console:
            try:
                async with factory() as session:
                    conn = await session.get(SearchConnection, site.id)
                signals, query_data, warnings = await console(client, s, site, conn, pages)
                notes.extend(warnings)
                sources.append("Search Console")
                if not signals and not warnings and not (query_data and query_data.get("rows")):
                    notes.append(
                        "No matching query gaps or measurable declines in the sampled search data."
                    )
            except (
                AppError,
                httpx.HTTPError,
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                AttributeError,
            ):
                notes.append("Search Console unavailable. Check the connection and permissions.")
        seed, commercial = discover(pages, query_data)
        signals = [*commercial, *signals]
        if options.paid_keyword:
            seed = Seed(options.paid_keyword, "Supplied for this analysis.", next(iter(pages)))
        if options.auto_research and not seed:
            notes.append("No suitable topic was found. No DataForSEO requests were made.")
        if seed and (options.auto_research or options.paid_keyword):
            try:
                async with factory() as session:
                    await reserve_research(session, s)
                research_info = {"keyword": seed.keyword, "reason": seed.reason, "page": seed.page}
                ideas, warnings = await market(client, s, options, pages, seed)
                signals.extend(ideas)
                notes.extend(warnings)
                sources.append("DataForSEO")
                if not ideas:
                    notes.append("DataForSEO provided no additional page ideas for this keyword.")
            except AppError as exc:
                notes.append(exc.message)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError):
                notes.append("DataForSEO research unavailable.")
    report = await analyze(service, pages, signals)
    return {
        **report,
        "sources": sources,
        "pages": len(pages),
        "notes": notes,
        "research": research_info,
    }


async def process_growth(
    factory: Factory,
    settings: Settings,
    *,
    service: AIService | None = None,
    fetcher: SafeFetcher | None = None,
) -> bool:
    async with factory.begin() as session:
        # Never replay a paid request after a crash.
        await session.execute(
            update(GrowthRun)
            .where(
                GrowthRun.status == "running",
                GrowthRun.updated_at < datetime.now(UTC) - timedelta(minutes=16),
            )
            .values(status="failed", error="The analysis was interrupted. Start a new run.")
        )
        run = await session.scalar(
            select(GrowthRun)
            .where(GrowthRun.status == "queued")
            .order_by(GrowthRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not run:
            return False
        site = await session.get(Website, run.website_id)
        if not site:
            return False
        run.status = "running"
    report = None
    error = None
    try:
        if AITask.SEO_GROWTH.value not in settings.ai_enabled_tasks:
            raise AITaskDisabled()
        async with asyncio.timeout(900):
            report = await investigate(
                factory,
                settings,
                site,
                Options.model_validate(run.options),
                service or create_ai_service(settings),
                fetcher
                or SafeFetcher(
                    allowed_hosts(site.hostname),
                    timeout=settings.seo_audit_timeout_seconds,
                    max_bytes=settings.seo_audit_max_response_bytes,
                    delay_seconds=settings.seo_audit_request_delay_seconds,
                ),
            )
    except AIError as exc:
        error = str(exc)
    except Exception as exc:
        logger.warning("Growth analysis %s failed (%s)", run.id, type(exc).__name__)
        error = "Analysis could not finish. Please try again."
    async with factory.begin() as session:
        await session.execute(
            update(GrowthRun)
            .where(GrowthRun.id == run.id, GrowthRun.status == "running")
            .values(status="failed" if error else "completed", report=report, error=error)
        )
    return True
