from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import CurrentUser
from app.core.exceptions import AppError
from app.infrastructure.database.session import get_db_session
from app.modules.seo.repository import AuditRepository
from app.modules.seo.schemas import (
    AuditDetail,
    AuditedPageResponse,
    AuditList,
    AuditRunResponse,
    FindingResponse,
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
        run=AuditRunResponse.model_validate(run),
        pages=[AuditedPageResponse.model_validate(page) for page in pages],
        findings=[FindingResponse.model_validate(finding) for finding in findings],
    )
