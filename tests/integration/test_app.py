from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError


class FailingConnection:
    async def __aenter__(self) -> None:
        raise SQLAlchemyError("database unavailable")

    async def __aexit__(self, *args: object) -> None:
        return None


class FailingEngine:
    def connect(self) -> FailingConnection:
        return FailingConnection()


def test_health_does_not_require_database(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_contains_only_retained_endpoints(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/health",
        "/ready",
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/me",
        "/api/v1/workspaces/current",
        "/api/v1/websites",
        "/api/v1/seo/websites/{website_id}/audits",
        "/api/v1/seo/websites/{website_id}/search",
        "/api/v1/seo/websites/{website_id}/growth",
        "/api/v1/seo/audits/{run_id}",
    }


def test_retired_product_endpoints_are_not_exposed(client: TestClient) -> None:
    for path in ("clients", "articles", "consultant", "interviews"):
        response = client.get(f"/api/v1/{path}")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "http_404"


def test_readiness_returns_standard_error_when_database_is_unavailable(
    client: TestClient,
) -> None:
    application = cast(FastAPI, client.app)
    original_engine = application.state.engine
    application.state.engine = FailingEngine()
    try:
        response = client.get("/ready")
    finally:
        application.state.engine = original_engine

    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "database_unavailable", "message": "The database is unavailable"}
    }
