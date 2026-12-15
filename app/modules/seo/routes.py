from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import CurrentUser
from app.core.config import Settings
from app.core.exceptions import AppError
from app.infrastructure.database.session import get_db_session
from app.modules.seo.essentials import IDS
from app.modules.seo.models import ResearchUsage, SearchConnection
from app.modules.seo.repository import AuditRepository
from app.modules.seo.schemas import (
    AuditDetail,
    AuditedPageResponse,
    AuditList,
    AuditRunResponse,
    CheckResult,
    FindingResponse,
)
from app.modules.seo.search_providers import (
    authorize,
    connect,
    oauth_ready,
    performance,
    problem,
    research,
    research_ready,
)
from app.modules.seo.service import AuditService
from app.modules.websites.repository import WebsiteRepository
from app.modules.workspaces.repository import WorkspaceRepository
from app.modules.workspaces.service import WorkspaceService

router = APIRouter(prefix="/seo", tags=["seo"])


async def _workspace_id(user: CurrentUser, session: AsyncSession) -> UUID:
    workspace, _ = await WorkspaceService(WorkspaceRepository(session)).get_default(user_id=user.id)
    return workspace.id


@router.post(
    "/websites/{website_id}/audits",
    response_model=AuditRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_audit(
    website_id: UUID,
    request: Request,
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    max_pages: Annotated[int, Query(ge=1, le=20)] = 20,
) -> AuditRunResponse:
    workspace_id = await _workspace_id(current_user, session)
    run = await AuditService(
        AuditRepository(session), WebsiteRepository(session), request.app.state.settings
    ).start(website_id, workspace_id, max_pages)
    return AuditRunResponse.model_validate(run)


@router.get("/websites/{website_id}/audits", response_model=AuditList)
async def list_audits(
    website_id: UUID,
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuditList:
    workspace_id = await _workspace_id(current_user, session)
    if await WebsiteRepository(session).get(website_id, workspace_id) is None:
        raise AppError(status_code=404, code="website_not_found", message="Website not found")
    runs = await AuditRepository(session).list_for_website(website_id)
    return AuditList(items=[AuditRunResponse.model_validate(run) for run in runs])


@router.get("/audits/{run_id}", response_model=AuditDetail)
async def audit_detail(
    run_id: UUID,
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuditDetail:
    workspace_id = await _workspace_id(current_user, session)
    repository = AuditRepository(session)
    run = await repository.get_for_workspace(run_id, workspace_id)
    if run is None:
        raise AppError(status_code=404, code="audit_not_found", message="Audit not found")
    pages, findings = await repository.detail(run)
    return AuditDetail(
        checks=[
            CheckResult.model_validate(row)
            for row in (run.technical or {}).get("checks", [])
            if row["id"] in IDS
        ],
        run=AuditRunResponse.model_validate(run),
        pages=[AuditedPageResponse.model_validate(page) for page in pages],
        findings=[
            FindingResponse.model_validate(finding)
            for finding in findings
            if finding.rule_id in {"ai_recommendation", "ai_opportunity"}
            and (finding.evidence or {}).get("check_id") in IDS
        ],
    )


class SearchAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["status", "authorize", "connect", "disconnect", "performance", "research"]
    state: str | None = Field(default=None, max_length=2048)
    code: str | None = Field(default=None, max_length=2048)
    keyword: str | None = Field(default=None, max_length=80)
    location: Literal[2840, 2826, 2124, 2036, 2276, 2356] = 2840
    language: Literal["en", "de"] = "en"


@router.post("/websites/{website_id}/search")
async def search_tools(
    website_id: UUID,
    request: Request,
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    body: SearchAction,
) -> dict[str, Any]:
    workspace = await _workspace_id(current_user, session)
    site = await WebsiteRepository(session).get(website_id, workspace)
    if not site:
        raise AppError(status_code=404, code="website_not_found", message="Website not found")
    s: Settings = request.app.state.settings
    owner = f"{current_user.id}/{website_id}"
    conn = await session.get(SearchConnection, website_id)
    if body.action == "status":
        return {
            "google": oauth_ready(s),
            "connected": bool(conn or s.seo_gsc_tokens.get(str(website_id))),
            "disconnectable": bool(conn),
            "research": research_ready(s),
        }
    if body.action == "disconnect":
        if conn:
            await session.delete(conn)
        return {"ok": True}
    if body.action == "authorize":
        return {"url": authorize(s, owner)}
    try:
        async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
            if body.action == "connect":
                if not body.code or not body.state:
                    raise problem("Missing Google sign-in details.", 400)
                await session.merge(await connect(client, s, site, owner, body.state, body.code))
                return {"ok": True}
            if body.action == "performance":
                return await performance(client, s, site, conn)
            if not body.keyword or not body.keyword.strip():
                raise problem("Enter a keyword.", 400)
            if not research_ready(s):
                raise problem("DataForSEO is not configured.", 503)
            # Reserve before dispatch, including timeouts where the vendor may still bill.
            stmt = insert(ResearchUsage).values(
                day=datetime.now(UTC).date().isoformat(), requests=1
            )
            reservation = await session.scalar(
                stmt.on_conflict_do_update(
                    index_elements=[ResearchUsage.day],
                    set_={"requests": ResearchUsage.requests + 1},
                    where=ResearchUsage.requests < s.dataforseo_daily_limit,
                ).returning(ResearchUsage.requests)
            )
            if not reservation:
                raise problem("The daily keyword research limit has been reached.", 429)
            await session.commit()
            return await research(client, s, body.keyword.strip(), body.location, body.language)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        raise problem(
            "Search data could not be retrieved. Check provider access and try again."
        ) from exc
