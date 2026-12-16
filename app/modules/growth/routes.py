from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import CurrentUser
from app.core.config import Settings
from app.core.exceptions import AppError
from app.infrastructure.ai.tasks import AITask
from app.infrastructure.database.session import get_db_session
from app.modules.growth.models import GrowthRun
from app.modules.growth.schemas import Options
from app.modules.seo.models import SearchConnection
from app.modules.seo.search_providers import research_ready
from app.modules.websites.models import Website
from app.modules.workspaces.repository import WorkspaceRepository
from app.modules.workspaces.service import WorkspaceService

router = APIRouter(prefix="/seo/websites/{website_id}/growth", tags=["growth"])
Session = Annotated[AsyncSession, Depends(get_db_session)]


async def website(website_id: UUID, current_user: CurrentUser, session: Session) -> Website:
    workspace, _ = await WorkspaceService(WorkspaceRepository(session)).get_default(
        user_id=current_user.id
    )
    site = await session.scalar(
        select(Website).where(Website.id == website_id, Website.workspace_id == workspace.id)
    )
    if not site:
        raise AppError(status_code=404, code="website_not_found", message="Website not found")
    return site


Site = Annotated[Website, Depends(website)]


@router.get("")
async def latest(site: Site, request: Request, session: Session) -> dict[str, Any]:
    s: Settings = request.app.state.settings
    run = await session.scalar(
        select(GrowthRun)
        .where(GrowthRun.website_id == site.id)
        .order_by(GrowthRun.created_at.desc())
        .limit(1)
    )
    connected = bool(
        await session.get(SearchConnection, site.id) or s.seo_gsc_tokens.get(str(site.id))
    )
    return {
        "enabled": AITask.SEO_GROWTH.value in s.ai_enabled_tasks,
        "connected": connected,
        "research": research_ready(s),
        "run": None
        if not run
        else {
            "id": run.id,
            "status": run.status,
            "created_at": run.created_at,
            "report": run.report,
            "error": run.error,
        },
    }


@router.post("", status_code=202)
async def start(site: Site, request: Request, session: Session, body: Options) -> dict[str, UUID]:
    s: Settings = request.app.state.settings
    if AITask.SEO_GROWTH.value not in s.ai_enabled_tasks:
        raise AppError(
            status_code=409, code="growth_disabled", message="The Growth Agent is disabled."
        )
    if (body.auto_research or body.paid_keyword) and not research_ready(s):
        raise AppError(
            status_code=409, code="research_disabled", message="DataForSEO is unavailable."
        )
    await session.execute(select(Website.id).where(Website.id == site.id).with_for_update())
    active = await session.scalar(
        select(GrowthRun).where(
            GrowthRun.website_id == site.id, GrowthRun.status.in_(["queued", "running"])
        )
    )
    if active:
        raise AppError(
            status_code=409, code="growth_busy", message="An analysis is already running."
        )
    run = GrowthRun(website_id=site.id, status="queued", options=body.model_dump())
    session.add(run)
    await session.flush()
    return {"id": run.id}
