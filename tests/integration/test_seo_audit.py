from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from alembic import command
from app.core.config import Settings
from app.infrastructure.ai.contracts import AICreditsRequired
from app.infrastructure.ai.service import AIService
from app.infrastructure.database.session import create_engine, create_session_factory
from app.main import create_app
from app.modules.auth.models import User
from app.modules.seo.crawl.fetcher import FetchResult, SafeFetcher
from app.modules.seo.models import AuditRun, Finding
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


class FakeAIProvider:
    model = "test/seo-model"

    async def generate(
        self,
        *,
        instructions: str,
        input_text: str,
        max_output_tokens: int,
        model: str,
        output_schema: dict[str, Any] | None = None,
    ) -> str:
        candidate = json.loads(input_text)["candidates"][0]
        assert candidate.pop("collection") == "fixes"
        return json.dumps(
            {
                "fixes": [
                    dict(
                        **candidate,
                        title="HTTP error",
                        observation="404",
                        explanation="Page missing",
                        recommended_action="Restore page",
                        expected_benefit="Restore access",
                        implementation_example=None,
                        verification="Recrawl",
                        impact="high",
                        effort="low",
                        confidence="high",
                    )
                ],
                "opportunities": [],
            }
        )


class ErrorFetcher(FakeFetcher):
    async def get(self, url: str) -> FetchResult:
        return FetchResult(url, url, 404, "text/plain", b"", 0)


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
    assert body["run"]["coverage"] == {"known": 1, "checked": 1, "unchecked": 0}
    history = client.get(f"/api/v1/seo/websites/{website_id}/audits", headers=owner)
    assert history.json()["items"][0]["coverage"] == body["run"]["coverage"]
    assert {finding["rule_id"] for finding in body["findings"]} == set()
    assert body["run"]["ai_status"] == "disabled"
    assert len(body["checks"]) == 15
    assert body["checks"][12]["status"] == "review"
    assert body["checks"][11]["status"] == "unavailable"


def test_audit_persists_ai_recommendation(
    audit_context: tuple[TestClient, Settings],
) -> None:
    client, settings = audit_context
    settings.ai_enabled_tasks = ["seo_fix_recommendations"]
    settings.ai_default_provider = "openrouter"
    owner = _register(client, "ai_owner")
    website = client.post("/api/v1/websites", headers=owner, json={"url": "https://example.com"})
    website_id = website.json()["id"]
    queued = client.post(f"/api/v1/seo/websites/{website_id}/audits", headers=owner)
    assert queued.status_code == 202
    assert queued.json()["ai_status"] == "pending"

    async def run_worker() -> None:
        engine = create_engine(settings)
        try:
            assert await process_next(
                create_session_factory(engine),
                settings,
                fetcher_factory=ErrorFetcher,
                ai_service=AIService(settings, {"openrouter": FakeAIProvider()}),
            )
        finally:
            await engine.dispose()

    asyncio.run(run_worker())
    detail = client.get(f"/api/v1/seo/audits/{queued.json()['id']}", headers=owner)
    assert detail.status_code == 200
    body = detail.json()
    assert body["run"]["status"] == "completed"
    assert body["run"]["ai_status"] == "completed"
    assert {finding["rule_id"] for finding in body["findings"]} == {
        "ai_recommendation",
    }
    recommendation = next(
        finding for finding in body["findings"] if finding["rule_id"] == "ai_recommendation"
    )
    assert recommendation["evidence"]["check_id"] == "ESS-001"
    assert body["run"]["ai_prompt_version"] == "3.0.0"

    async def restore_pending_ai() -> None:
        engine = create_engine(settings)
        try:
            async with create_session_factory(engine).begin() as session:
                run = await session.get(AuditRun, UUID(queued.json()["id"]))
                assert run is not None
                assert run.ai_reviews and run.ai_reviews[-1]["fixes"] == 1
                assert run.ai_reviews[-1]["opportunities"] == 0
                assert run.ai_reviews[-1]["prompt_version"] == "3.0.0"
                run.ai_status = "pending"
                await session.execute(
                    delete(Finding).where(
                        Finding.run_id == run.id, Finding.rule_id == "ai_recommendation"
                    )
                )
        finally:
            await engine.dispose()

    asyncio.run(restore_pending_ai())
    asyncio.run(run_worker())
    reviewed_again = client.get(f"/api/v1/seo/audits/{queued.json()['id']}", headers=owner).json()
    assert reviewed_again["run"]["ai_status"] == "completed"
    assert (
        sum(finding["rule_id"] == "ai_recommendation" for finding in reviewed_again["findings"])
        == 1
    )

    class InvalidAIProvider(FakeAIProvider):
        async def generate(
            self,
            *,
            instructions: str,
            input_text: str,
            max_output_tokens: int,
            model: str,
            output_schema: dict[str, Any] | None = None,
        ) -> str:
            return "not JSON"

    second = client.post(f"/api/v1/seo/websites/{website_id}/audits", headers=owner)
    assert second.status_code == 202

    async def run_with_invalid_ai() -> None:
        engine = create_engine(settings)
        try:
            assert await process_next(
                create_session_factory(engine),
                settings,
                fetcher_factory=FakeFetcher,
                ai_service=AIService(settings, {"openrouter": InvalidAIProvider()}),
            )
        finally:
            await engine.dispose()

    asyncio.run(run_with_invalid_ai())
    failed_ai = client.get(f"/api/v1/seo/audits/{second.json()['id']}", headers=owner).json()
    assert failed_ai["run"]["status"] == "completed"
    assert failed_ai["run"]["ai_status"] == "failed"
    assert {finding["rule_id"] for finding in failed_ai["findings"]} == set()

    class CreditsAIProvider(FakeAIProvider):
        async def generate(
            self,
            *,
            instructions: str,
            input_text: str,
            max_output_tokens: int,
            model: str,
            output_schema: dict[str, Any] | None = None,
        ) -> str:
            raise AICreditsRequired()

    third = client.post(f"/api/v1/seo/websites/{website_id}/audits", headers=owner)
    assert third.status_code == 202

    async def run_without_credits() -> None:
        engine = create_engine(settings)
        try:
            assert await process_next(
                create_session_factory(engine),
                settings,
                fetcher_factory=FakeFetcher,
                ai_service=AIService(settings, {"openrouter": CreditsAIProvider()}),
            )
        finally:
            await engine.dispose()

    asyncio.run(run_without_credits())
    credits = client.get(f"/api/v1/seo/audits/{third.json()['id']}", headers=owner).json()
    assert credits["run"]["status"] == "completed"
    assert credits["run"]["ai_status"] == "credits_required"


def test_search_connections(
    audit_context: tuple[TestClient, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    from urllib.parse import parse_qs, urlsplit

    import httpx
    from cryptography.fernet import Fernet
    from pydantic import SecretStr

    client, settings = audit_context
    owner = _register(client, "search")
    other = _register(client, "outside")
    site = client.post(
        "/api/v1/websites", headers=owner, json={"url": "https://example.com"}
    ).json()
    path = f"/api/v1/seo/websites/{site['id']}/search"
    assert client.post(path, headers=other, json={"action": "status"}).status_code == 404
    assert client.post(path, headers=owner, json={"action": "status"}).json()["google"] is False
    settings.google_client_id = "client"
    settings.google_client_secret = SecretStr("secret")
    settings.seo_token_key = SecretStr(Fernet.generate_key().decode())
    settings.dataforseo_login = SecretStr("login")
    settings.dataforseo_password = SecretStr("password")
    settings.dataforseo_daily_limit = 1
    from app.modules.seo.models import ResearchUsage

    async def reset_usage() -> None:
        engine = create_engine(settings)
        async with create_session_factory(engine).begin() as session:
            await session.execute(delete(ResearchUsage))
        await engine.dispose()

    asyncio.run(reset_usage())
    paid = []

    async def fake(
        self: httpx.AsyncClient, method: str, url: str, **kwargs: object
    ) -> httpx.Response:
        payload: object
        if url.endswith("/token"):
            payload = {"access_token": "access", "refresh_token": "refresh"}
        elif url.endswith("/sites"):
            payload = {
                "siteEntry": [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"}]
            }
        elif url.endswith("/searchAnalytics/query"):
            assert "sc-domain%3Aexample.com" in url
            payload = {
                "rows": [
                    {
                        "keys": ["example", "https://example.com/"],
                        "clicks": 2,
                        "impressions": 10,
                        "ctr": 0.2,
                        "position": 3.1,
                    }
                ]
            }
        else:
            assert url.startswith("https://api.dataforseo.com/v3/")
            paid.append(url)
            item = (
                {"keyword": "example", "keyword_info": {"search_volume": 290}}
                if "keyword_ideas" in url
                else {
                    "type": "organic",
                    "rank_group": 1,
                    "title": "Result",
                    "url": "https://example.org/",
                }
            )
            payload = {
                "status_code": 20000,
                "tasks": [{"status_code": 20000, "result": [{"items": [item]}]}],
            }
        return httpx.Response(200, json=payload, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx.AsyncClient, "request", fake)
    auth = client.post(path, headers=owner, json={"action": "authorize"}).json()
    state = parse_qs(urlsplit(auth["url"]).query)["state"][0]
    assert (
        client.post(
            path, headers=owner, json={"action": "connect", "state": "bad", "code": "abc"}
        ).status_code
        == 400
    )
    assert client.post(
        path, headers=owner, json={"action": "connect", "state": state, "code": "abc"}
    ).json() == {"ok": True}
    result = client.post(path, headers=owner, json={"action": "performance"})
    assert result.json()["rows"][0]["clicks"] == 2
    assert "refresh" not in result.text
    assert not paid
    query = {"action": "research", "keyword": "example"}
    data = client.post(path, headers=owner, json=query).json()
    assert data["ideas"][0]["volume"] == 290
    assert data["organic"][0]["rank"] == 1
    assert client.post(path, headers=owner, json=query).status_code == 429
    assert len(paid) == 2
    assert client.post(path, headers=owner, json={"action": "disconnect"}).status_code == 200
    assert client.post(path, headers=owner, json={"action": "performance"}).status_code == 409
    asyncio.run(reset_usage())


def test_growth_worker_and_isolation(audit_context: tuple[TestClient, Settings]) -> None:
    from app.modules.growth.runner import process_growth

    client, settings = audit_context
    owner = _register(client, "growth")
    other = _register(client, "othergrowth")
    site = client.post(
        "/api/v1/websites", headers=owner, json={"url": "https://example.com"}
    ).json()
    path = f"/api/v1/seo/websites/{site['id']}/growth"
    assert client.get(path, headers=other).status_code == 404
    assert client.post(path, headers=owner, json={}).status_code == 409
    settings.ai_enabled_tasks = ["seo_growth"]
    settings.ai_provider_overrides = {"seo_growth": "fake"}
    assert client.post(path, headers=owner, json={"paid_keyword": "example"}).status_code == 409
    assert client.post(path, headers=owner, json={"auto_research": True}).status_code == 409
    assert client.post(path, headers=owner, json={"use_search_console": True}).status_code == 202
    assert client.post(path, headers=owner, json={}).status_code == 409

    class GrowthProvider:
        model = "mock"
        calls = 0

        async def generate(self, **kwargs: Any) -> str:
            self.calls += 1
            data = json.loads(kwargs["input_text"])
            if self.calls == 1:
                assert "pages" not in data
                return '{"inspect":["E1"]}'
            assert data["pages"]["https://example.com/"]["title"] == "Home"
            item = dict(
                evidence_id="E1",
                priority="medium",
                title="Describe this page",
                action="Add a description.",
                reason="Help visitors.",
                verify="Inspect HTML.",
            )
            return json.dumps({"suggestions": [item, item, {**item, "evidence_id": "E99"}]})

    async def work() -> None:
        engine = create_engine(settings)
        provider = GrowthProvider()
        try:
            assert await process_growth(
                create_session_factory(engine),
                settings,
                service=AIService(settings, {"fake": provider}),
                fetcher=FakeFetcher({"example.com"}),
            )
            assert provider.calls == 2
        finally:
            await engine.dispose()

    asyncio.run(work())
    run = client.get(path, headers=owner).json()["run"]
    assert run["status"] == "completed"
    report = run["report"]
    assert report["notes"] and report["sources"] == ["Website crawl"]
    assert len(report["recommendations"]) == 1
    assert report["recommendations"][0]["pages"] == ["https://example.com/"]
    assert "meta description" in report["recommendations"][0]["observation"]
    assert client.get(path, headers=other).status_code == 404
