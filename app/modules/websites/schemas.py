from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WebsiteCreate(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class WebsiteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    origin: str
    hostname: str
    verification_status: str
    created_at: datetime


class WebsiteList(BaseModel):
    items: list[WebsiteResponse]
