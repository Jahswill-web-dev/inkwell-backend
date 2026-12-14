from __future__ import annotations

from uuid import UUID

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.seo.models import AuditRun
from app.modules.seo.repository import AuditRepository
from app.modules.websites.repository import WebsiteRepository


class AuditService:
    def __init__(
        self, audits: AuditRepository, websites: WebsiteRepository, settings: Settings
    ) -> None:
        self.audits = audits
        self.websites = websites
        self.settings = settings

    async def start(self, website_id: UUID, workspace_id: UUID, max_pages: int) -> AuditRun:
        website = await self.websites.get(website_id, workspace_id)
        if website is None:
            raise AppError(status_code=404, code="website_not_found", message="Website not found")
        run = await self.audits.create(website, min(max_pages, self.settings.seo_audit_max_pages))
        if run is None:
            raise AppError(
                status_code=409, code="audit_in_progress", message="An audit is already in progress"
            )
        return run
