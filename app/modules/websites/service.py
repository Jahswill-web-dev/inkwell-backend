from __future__ import annotations

from uuid import UUID

from app.modules.seo.crawl.url_policy import normalize_website_url
from app.modules.websites.models import Website
from app.modules.websites.repository import WebsiteRepository


class WebsiteService:
    def __init__(self, repository: WebsiteRepository) -> None:
        self.repository = repository

    async def create(self, url: str, workspace_id: UUID) -> Website:
        origin, hostname = normalize_website_url(url)
        existing = await self.repository.by_origin(origin, workspace_id)
        if existing is not None:
            return existing
        return await self.repository.add(
            Website(workspace_id=workspace_id, origin=origin, hostname=hostname)
        )
