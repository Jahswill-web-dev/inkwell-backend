"""Build bounded technical evidence and validate both AI collections."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.infrastructure.ai.contracts import AIInvalidOutput
from app.infrastructure.ai.service import AIService
from app.infrastructure.ai.tasks import AITask
from app.modules.seo.checks import FindingDraft
from app.modules.seo.essentials import PROMPT_ID as PROMPT_ID
from app.modules.seo.essentials import Row
from app.prompts.loader import Prompt, load_prompt

CAPABILITIES = frozenset({"essential_observations"})


def audit_prompt() -> Prompt:
    return load_prompt(PROMPT_ID, CAPABILITIES)


class StrictOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Reference(StrictOutput):
    source_id: str = Field(min_length=2, max_length=8)
    field: str | None


class Recommendation(StrictOutput):
    check_id: str
    category: str
    title: str = Field(min_length=1, max_length=120)
    evidence_references: list[Reference] = Field(min_length=1, max_length=40)
    observation: str = Field(min_length=1, max_length=320)
    explanation: str = Field(min_length=1, max_length=320)
    recommended_action: str = Field(min_length=1, max_length=400)
    expected_benefit: str = Field(min_length=1, max_length=240)
    implementation_example: str | None = Field(max_length=400)
    verification: str = Field(min_length=1, max_length=300)
    impact: Literal["high", "medium", "low"]
    effort: Literal["high", "medium", "low"]
    confidence: Literal["high", "medium"]


class SEOReviewOutput(StrictOutput):
    fixes: list[Recommendation] = Field(max_length=15)
    opportunities: list[Recommendation] = Field(max_length=15)


class Candidate(StrictOutput):
    collection: Literal["fixes", "opportunities"]
    check_id: str
    category: str
    evidence_references: list[Reference]


def build_audit_input(
    rows: list[Row], prompt: Prompt, budget: int
) -> tuple[str, list[Candidate], dict[str, str]]:
    checks = {c.id: c.category for c in prompt.checks}
    urls: dict[str, str] = {}
    candidates = []
    evidence = {}
    for row in rows:
        code = row["id"]
        if code not in checks or row["status"] != "review" or not row["observations"]:
            continue
        refs = []
        for obs in row["observations"][:5]:
            key = f"P{len(urls) + 1}"
            urls[key] = obs["url"]
            evidence[key] = {"url": obs["url"][:500], "detail": obs["detail"]}
            refs.append(Reference(source_id=key, field=code))
        confirmed = code == "ESS-001" or (
            code == "ESS-005" and all(o["detail"].startswith("HTTP 5") for o in row["observations"])
        )
        candidates.append(
            Candidate(
                collection="fixes" if confirmed else "opportunities",
                check_id=code,
                category=checks[code],
                evidence_references=refs,
            )
        )
    payload = {
        "max_items": budget,
        "evidence": evidence,
        "candidates": [c.model_dump() for c in candidates],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")), candidates, urls


async def review_audit(ai_service: AIService, rows: list[Row]) -> list[FindingDraft]:
    prompt = audit_prompt()
    budget = min(15, max(1, ai_service.settings.ai_max_output_tokens // 400))
    data, candidates, urls = build_audit_input(rows, prompt, budget)
    if not candidates:
        return []
    result = await ai_service.generate(
        task=AITask.SEO_FIX_RECOMMENDATIONS,
        instructions=prompt.instructions,
        input_text=data,
        output_schema=SEOReviewOutput,
    )
    drafts: list[FindingDraft] = []
    seen: set[tuple[str, str]] = set()
    for collection, items in (
        ("fixes", result.data.fixes),
        ("opportunities", result.data.opportunities),
    ):
        for item in items:
            refs = {(r.source_id, r.field) for r in item.evidence_references}
            matches = [
                c
                for c in candidates
                if c.collection == collection
                and c.check_id == item.check_id
                and c.category == item.category
                and all((r.source_id, r.field) in refs for r in c.evidence_references)
            ]
            if not matches or refs != {
                (r.source_id, r.field) for c in matches for r in c.evidence_references
            }:
                continue
            affected = list(
                dict.fromkeys(urls[c.evidence_references[0].source_id] for c in matches)
            )
            keys = {(item.check_id, url) for url in affected}
            if keys & seen or len(drafts) >= budget:
                continue
            seen.update(keys)
            evidence: dict[str, str | int | None] = item.model_dump(exclude={"evidence_references"})
            evidence.update(
                {
                    "issue": item.title,
                    "action": item.recommended_action,
                    "references": json.dumps(
                        [
                            {**r.model_dump(), "url": urls[r.source_id]}
                            for r in item.evidence_references
                        ]
                    ),
                    "affected_urls": "\n".join(affected),
                    "provider": result.provider,
                    "model": result.model,
                    "prompt_id": prompt.id,
                    "prompt_version": prompt.version,
                }
            )
            drafts.append(
                FindingDraft(
                    "ai_recommendation" if collection == "fixes" else "ai_opportunity",
                    item.impact if collection == "fixes" else "info",
                    affected[0],
                    f"{item.title}: {item.recommended_action}"[:500],
                    evidence,
                )
            )
    if not drafts and (result.data.fixes or result.data.opportunities):
        raise AIInvalidOutput()
    return drafts
