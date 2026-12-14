from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import CurrentUser
from app.infrastructure.database.session import get_db_session
from app.modules.websites.repository import WebsiteRepository
from app.modules.websites.schemas import WebsiteCreate, WebsiteList, WebsiteResponse
from app.modules.websites.service import WebsiteService
from app.modules.workspaces.repository import WorkspaceRepository
from app.modules.workspaces.service import WorkspaceService

router = APIRouter(prefix="/websites", tags=["websites"])


@router.post("", response_model=WebsiteResponse, status_code=status.HTTP_201_CREATED)
async def create_website(
    payload: WebsiteCreate,
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WebsiteResponse:
    workspace, _ = await WorkspaceService(WorkspaceRepository(session)).get_default(
        user_id=current_user.id
    )
    website = await WebsiteService(WebsiteRepository(session)).create(payload.url, workspace.id)
    return WebsiteResponse.model_validate(website)


@router.get("", response_model=WebsiteList)
async def list_websites(
    current_user: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WebsiteList:
    workspace, _ = await WorkspaceService(WorkspaceRepository(session)).get_default(
        user_id=current_user.id
    )
    websites = await WebsiteRepository(session).list(workspace.id)
    return WebsiteList(items=[WebsiteResponse.model_validate(site) for site in websites])
