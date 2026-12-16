from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuditCoverage(BaseModel):
    known: int
    checked: int
    unchecked: int


class AuditRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    website_id: UUID
    status: str
    max_pages: int
    pages_crawled: int
    coverage: AuditCoverage | None = None
    ai_status: str
    ai_prompt_version: str | None = None
    started_at: datetime | None
    finished_at: datetime | None
    failure_reason: str | None
    created_at: datetime


class AuditedPageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    requested_url: str
    final_url: str | None
    status_code: int | None
    error: str | None
    title: str | None
    description: str | None
    canonical: str | None
    robots_directive: str | None
    h1_count: int
    redirect_count: int
    discovered_from: str | None


class FindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    page_id: UUID | None
    rule_id: str
    severity: str
    url: str
    message: str
    evidence: dict[str, str | int | None]


class CheckResult(BaseModel):
    id: str
    name: str
    category: str
    status: str
    sampled: int
    reason: str
    observations: list[dict[str, str]]


class AuditDetail(BaseModel):
    checks: list[CheckResult] = []
    run: AuditRunResponse
    pages: list[AuditedPageResponse]
    findings: list[FindingResponse]


class AuditList(BaseModel):
    items: list[AuditRunResponse]
