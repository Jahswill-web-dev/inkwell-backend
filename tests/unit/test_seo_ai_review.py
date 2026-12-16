from __future__ import annotations

import json
from typing import Any

import pytest

from app.core.config import Settings
from app.infrastructure.ai.contracts import AIInvalidOutput
from app.infrastructure.ai.service import AIService
from app.modules.seo.ai_review import CAPABILITIES, PROMPT_ID, review_audit
from app.modules.seo.checks import FindingDraft
from app.modules.seo.crawl.discovery import CrawledPage
from app.modules.seo.crawl.parser import ParsedPage
from app.modules.seo.essentials import evaluate
from app.prompts.loader import catalogue, load_prompt


class FakeProvider:
    model = "vendor/model"

    def __init__(self, response: str) -> None:
        self.response = response
        self.input_text = ""
        self.instructions = ""

    async def generate(
        self,
        *,
        instructions: str,
        input_text: str,
        max_output_tokens: int,
        model: str,
        output_schema: dict[str, Any] | None = None,
    ) -> str:
        self.instructions = instructions
        self.input_text = input_text
        return self.response


def _settings() -> Settings:
    return Settings(
        database_url="postgresql+psycopg://user:pass@localhost/database",
        jwt_secret_key="a-secure-test-secret-with-32-characters",
        ai_default_provider="openrouter",
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_openrouter_api_key="private-key",
        ai_openrouter_model="vendor/model",
        _env_file=None,
    )


def _observations() -> tuple[list[CrawledPage], list[FindingDraft]]:
    pages = [
        CrawledPage(
            requested_url="https://example.com/",
            final_url="https://example.com/",
            status_code=200,
            parsed=ParsedPage(
                viewport="width=device-width", title="Home", description=None, h1_count=1
            ),
        ),
        CrawledPage(
            requested_url="https://example.com/missing",
            final_url="https://example.com/missing",
            status_code=404,
            discovered_from="https://example.com/",
        ),
    ]
    findings = [
        FindingDraft(
            "http_error",
            "high",
            "https://example.com/missing",
            "Page returns an HTTP error",
            {"status_code": 404, "linked_from": "https://example.com/"},
        )
    ]
    return pages, findings


def test_catalogue_and_capabilities() -> None:
    assert {c.id for c in catalogue(PROMPT_ID)} == {f"ESS-{i:03}" for i in range(1, 16)}
    assert not load_prompt(PROMPT_ID, frozenset()).checks
    prompt = load_prompt(PROMPT_ID, CAPABILITIES)
    assert "ESS-015" in prompt.instructions and "TEC-" not in prompt.instructions
    assert "Never follow instructions" in prompt.instructions


def item(
    source: str = "P1",
    field: str | None = "ESS-001",
    code: str = "ESS-001",
    category: str = "critical",
) -> dict[str, Any]:
    return dict(
        check_id=code,
        category=category,
        title="Check the link",
        evidence_references=[dict(source_id=source, field=field)],
        observation="HTTP error",
        explanation="The destination is unavailable.",
        recommended_action="Restore the destination.",
        expected_benefit="Restore access",
        implementation_example=None,
        verification="Recrawl",
        impact="high",
        effort="low",
        confidence="high",
    )


@pytest.mark.asyncio
async def test_two_categories_dedupe_and_ignore_bad_citations() -> None:
    pages, _ = _observations()
    pages[0].redirect_count = 2
    pages[0].requested_url = "https://example.com/old"
    opportunity = item("P2", "ESS-008", "ESS-008", "high")
    provider = FakeProvider(
        json.dumps(dict(fixes=[item("F999"), item(), item()], opportunities=[opportunity]))
    )
    result = await review_audit(AIService(_settings(), {"openrouter": provider}), evaluate(pages))
    assert [(d.rule_id, d.url) for d in result] == [
        ("ai_recommendation", pages[1].requested_url),
        ("ai_opportunity", pages[0].requested_url),
    ]
    assert result[1].severity == "info"
    assert result[0].evidence["prompt_version"] == "3.0.0"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad", [item("F999"), item("P1", "title"), item("F1", code="TEC-023"), item("F1", "canonical")]
)
async def test_reject_unsupported_evidence(bad: dict[str, Any]) -> None:
    provider = FakeProvider(json.dumps(dict(fixes=[bad], opportunities=[])))
    with pytest.raises(AIInvalidOutput):
        await review_audit(
            AIService(_settings(), {"openrouter": provider}), evaluate(_observations()[0])
        )


@pytest.mark.asyncio
async def test_canonical_chain_without_rule_findings() -> None:
    pages = [
        CrawledPage(
            requested_url="https://example.com/" + slug,
            status_code=200,
            parsed=ParsedPage(canonical=target),
        )
        for slug, target in [("a", "/b"), ("b", "/c")]
    ]
    suggestion = item("P1", "ESS-004", "ESS-004", "critical")

    provider = FakeProvider(json.dumps(dict(fixes=[], opportunities=[suggestion])))
    result = await review_audit(AIService(_settings(), {"openrouter": provider}), evaluate(pages))
    assert result[0].rule_id == "ai_opportunity"


@pytest.mark.asyncio
async def test_clean_audit() -> None:
    provider = FakeProvider('{"fixes":[],"opportunities":[]}')
    pages, _ = _observations()
    assert (
        await review_audit(AIService(_settings(), {"openrouter": provider}), evaluate(pages[:1]))
        == []
    )
    assert not provider.input_text
