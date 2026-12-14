from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.websites.models import Website


class WebsiteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, website_id: UUID, workspace_id: UUID) -> Website | None:
        return cast(
            Website | None,
            await self.session.scalar(
                select(Website).where(
                    Website.id == website_id, Website.workspace_id == workspace_id
                )
            ),
        )

    async def by_origin(self, origin: str, workspace_id: UUID) -> Website | None:
        return cast(
            Website | None,
            await self.session.scalar(
                select(Website).where(
                    Website.origin == origin, Website.workspace_id == workspace_id
                )
            ),
        )

    async def list(self, workspace_id: UUID) -> list[Website]:
        result = await self.session.scalars(
            select(Website)
            .where(Website.workspace_id == workspace_id)
            .order_by(Website.created_at.desc())
        )
        return list(result.all())

    async def add(self, website: Website) -> Website:
        self.session.add(website)
        await self.session.flush()
        await self.session.refresh(website)
        return website
