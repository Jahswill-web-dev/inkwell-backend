"""Retired standalone APIs must not accept requests or appear in the API contract."""

import pytest
from fastapi.testclient import TestClient

ARTICLE = "46a42280-6ad8-4bb6-a29c-1604adbf0c31"
SECTION = "675bd099-ae1f-4246-b91e-a49b8077f65c"
INVITATIONS = f"/api/v1/articles/{ARTICLE}/invitations"
SECTION_INTERVIEWS = f"/api/v1/articles/{ARTICLE}/draft/sections/{SECTION}/interviews"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", INVITATIONS),
        ("GET", INVITATIONS),
        ("DELETE", f"{INVITATIONS}/{SECTION}"),
        ("GET", f"{INVITATIONS}/{SECTION}/transcript"),
        ("GET", "/api/v1/interviews/retired-token"),
        ("POST", "/api/v1/interviews/retired-token/voice/session"),
        ("PUT", f"/api/v1/interviews/retired-token/voice/sessions/{SECTION}"),
        ("POST", "/api/v1/interviews/retired-token/realtime"),
        ("POST", "/api/v1/interviews/retired-token/transcript"),
        ("POST", "/api/v1/interviews/retired-token/transcript/finalize"),
        ("POST", "/api/v1/webhooks/elevenlabs"),
        ("POST", SECTION_INTERVIEWS),
        ("GET", f"{SECTION_INTERVIEWS}/latest"),
        ("GET", f"{SECTION_INTERVIEWS}/{ARTICLE}"),
        ("PATCH", f"{SECTION_INTERVIEWS}/{ARTICLE}/answers"),
        ("POST", f"{SECTION_INTERVIEWS}/{ARTICLE}/generate"),
    ],
)
def test_retired_interview_endpoints_return_not_found(
    client: TestClient, method: str, path: str
) -> None:
    response = client.request(method, path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_404"


def test_openapi_excludes_retired_routes_and_keeps_shared_functionality(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert not any(
        path.startswith("/api/v1/interviews/")
        or "/invitations" in path
        or "/draft/sections/{section_id}/interviews" in path
        or path == "/api/v1/webhooks/elevenlabs"
        for path in paths
    )
    assert {
        "/api/v1/auth/register",
        "/api/v1/workspaces/current",
        "/api/v1/articles/{article_id}/draft/sections/{section_id}/generate",
        "/api/v1/consultant/interviews/{interview_id}",
    } <= set(paths)
