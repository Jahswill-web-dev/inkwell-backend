"""Bounded tool selection and grounded recommendations. No model-selected network targets."""

import json
from collections import defaultdict
from itertools import zip_longest
from typing import Any

from app.infrastructure.ai.contracts import AIInvalidOutput
from app.infrastructure.ai.service import AIService
from app.infrastructure.ai.tasks import AITask
from app.modules.growth.schemas import Plan, Review, Signal
from app.modules.growth.tools.pages import Page, on_page, relations
from app.prompts.loader import load_prompt


def catalogue(pages: dict[str, Page], external: list[Signal]) -> dict[str, Signal]:
    groups: dict[str, list[Signal]] = defaultdict(list)
    for signal in [*external, *relations(pages), *(s for p in pages.values() for s in on_page(p))]:
        if len(groups[signal.topic]) < 20:
            groups[signal.topic].append(signal)
    # Interleave topics so a large set of query rows cannot crowd out other tools.
    items = [s for row in zip_longest(*groups.values()) for s in row if s]
    return {f"E{i}": s for i, s in enumerate(items[:60], 1)}


async def analyze(
    service: AIService, pages: dict[str, Page], external: list[Signal]
) -> dict[str, Any]:
    candidates = catalogue(pages, external)
    plan = load_prompt("seo.growth.plan", frozenset())
    review = load_prompt("seo.growth.review", frozenset())
    result = await service.generate(
        task=AITask.SEO_GROWTH,
        instructions=plan.instructions,
        input_text=json.dumps(
            {"signals": {k: s.model_dump() for k, s in candidates.items()}}, ensure_ascii=False
        ),
        output_schema=Plan,
    )
    selected = {key: candidates[key] for key in result.data.inspect if key in candidates}
    if result.data.inspect and not selected:
        raise AIInvalidOutput()
    report: dict[str, Any] = {
        "model": result.model,
        "provider": result.provider,
        "plan_version": plan.version,
        "review_version": review.version,
        "signals": len(candidates),
        "inspected": len(selected),
        "recommendations": [],
    }
    if not selected:
        return report
    details = {url: pages[url].read() for s in selected.values() for url in s.pages}
    answer = await service.generate(
        task=AITask.SEO_GROWTH,
        instructions=review.instructions,
        input_text=json.dumps(
            {"signals": {k: s.model_dump() for k, s in selected.items()}, "pages": details},
            ensure_ascii=False,
        ),
        output_schema=Review,
    )
    used = set()
    for item in answer.data.suggestions:
        signal = selected.get(item.evidence_id)
        if not signal or item.evidence_id in used:
            continue
        if any("://" in v or "\x00" in v for v in item.model_dump().values()):
            continue
        used.add(item.evidence_id)
        report["recommendations"].append({**item.model_dump(), **signal.model_dump()})
    if answer.data.suggestions and not used:
        raise AIInvalidOutput()
    report["recommendations"].sort(key=lambda r: ["high", "medium", "low"].index(r["priority"]))
    return report
