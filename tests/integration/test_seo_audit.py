from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from alembic import command
from app.core.config import Settings
from app.infrastructure.database.session import create_engine, create_session_factory
from app.main import create_app
from app.modules.auth.models import User
from app.modules.seo.crawl.fetcher import FetchResult, SafeFetcher
from app.modules.workspaces.models import Workspace
from app.workers.seo_audit import process_next
from tests.integration.database_helpers import alembic_config, require_test_url

pytestmark = pytest.mark.database


class FakeFetcher(SafeFetcher):
    async def get(self, url: str) -> FetchResult:
        if url.endswith("/robots.txt"):
            return FetchResult(url, url, 404, "text/plain", b"", 0)
        if url.endswith("/sitemap.xml"):
            return FetchResult(url, url, 404, "text/xml", b"", 0)
        return FetchResult(
            url,
            url,
            200,
            "text/html",
            b"<html><head><title>Home</title></head><body><h1>Home</h1></body></html>",
            0,
        )


@pytest.fixture
def audit_context(settings: Settings) -> Iterator[tuple[TestClient, Settings]]:
    database_url = require_test_url(settings)
    command.upgrade(alembic_config(database_url), "head")
    test_settings = settings.model_copy(update={"database_url": database_url})

    async def clear() -> None:
        engine = create_engine(test_settings)
        try:
            async with create_session_factory(engine).begin() as session:
                await session.execute(delete(Workspace))
                await session.execute(delete(User))
        finally:
            await engine.dispose()

    asyncio.run(clear())
    with TestClient(create_app(test_settings)) as client:
        yield client, test_settings


def _register(client: TestClient, suffix: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"audit-{suffix}@example.com",
            "username": f"audit_{suffix}",
            "password": "correct horse battery staple",
        },
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_audit_persists_findings_and_enforces_workspace_access(
    audit_context: tuple[TestClient, Settings],
) -> None:
    client, settings = audit_context
    owner = _register(client, "owner")
    other = _register(client, "other")
    website = client.post(
        "/api/v1/websites", headers=owner, json={"url": "https://example.com/blog"}
    )
    assert website.status_code == 201
    website_id = website.json()["id"]
    assert website.json()["origin"] == "https://example.com"
    assert client.get("/api/v1/websites", headers=other).json()["items"] == []

    queued = client.post(f"/api/v1/seo/websites/{website_id}/audits", headers=owner)
    assert queued.status_code == 202
    run_id = queued.json()["id"]
    assert (
        client.post(f"/api/v1/seo/websites/{website_id}/audits", headers=owner).status_code == 409
    )
    assert client.get(f"/api/v1/seo/audits/{run_id}", headers=other).status_code == 404

    async def run_worker() -> None:
        engine = create_engine(settings)
        try:
            assert await process_next(
                create_session_factory(engine), settings, fetcher_factory=FakeFetcher
            )
        finally:
            await engine.dispose()

    asyncio.run(run_worker())
    detail = client.get(f"/api/v1/seo/audits/{run_id}", headers=owner)
    assert detail.status_code == 200
    body = detail.json()
    assert body["run"]["status"] == "completed"
    assert body["run"]["pages_crawled"] == 1
    assert {finding["rule_id"] for finding in body["findings"]} == {"missing_description"}
