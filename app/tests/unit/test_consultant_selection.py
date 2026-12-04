from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import SecretStr

from app.schemas.consultant import SelectionTarget
from app.services.consultant_selection import resolve_selection, utf16_slice


def section(*paragraphs: list[dict]) -> dict:
    return {
        "id": str(uuid4()),
        "title": "Section",
        "editor_state": json.dumps(
            {
                "root": {
                    "children": [
                        {"type": "paragraph", "children": children} for children in paragraphs
                    ]
                }
            }
        ),
    }


def target(value: dict, start: list[int], end: list[int], left: int, right: int) -> SelectionTarget:
    return SelectionTarget(
        section_id=value["id"],
        start={"path": start, "offset": left},
        end={"path": end, "offset": right},
    )


def test_exact_selection_disambiguates_repeated_text_and_preserves_input() -> None:
    value = section([{"type": "text", "text": "same same same", "format": 1}])
    original = value.copy()
    assert resolve_selection([value], [target(value, [0, 0], [0, 0], 5, 9)]) == "same"
    assert value == original


def test_selection_across_link_paragraph_and_section_boundaries() -> None:
    a = section(
        [
            {"type": "text", "text": "Before "},
            {"type": "link", "children": [{"type": "text", "text": "linked text"}]},
        ],
        [{"type": "text", "text": "Next paragraph"}],
    )
    b = section([{"type": "text", "text": "Other section"}])
    assert (
        resolve_selection(
            [a, b], [target(a, [0, 1, 0], [1, 0], 0, 4), target(b, [0, 0], [0, 0], 0, 5)]
        )
        == "linked text\n\nNext\n\nOther"
    )


def test_utf16_offsets_match_browser_emoji_offsets() -> None:
    assert utf16_slice("A😀 café", 1, 3) == "😀"
    assert utf16_slice("A😀 café", 4, 8) == "café"
    with pytest.raises(ValueError):
        utf16_slice("😀", 0, 1)


@pytest.mark.parametrize(
    "start,end,left,right",
    [
        ([9, 0], [9, 0], 0, 1),
        ([0, 0], [0, 0], 3, 2),
        ([0, 0], [0, 0], 0, 999),
        ([0, 0], [0, 0], 0, 0),
    ],
)
def test_invalid_or_empty_ranges_are_rejected(
    start: list[int], end: list[int], left: int, right: int
) -> None:
    value = section([{"type": "text", "text": "Text"}])
    with pytest.raises(ValueError):
        resolve_selection([value], [target(value, start, end, left, right)])


def test_duplicate_foreign_and_reversed_sections_are_rejected() -> None:
    a = section([{"type": "text", "text": "First"}])
    b = section([{"type": "text", "text": "Second"}])
    one, two = target(a, [0, 0], [0, 0], 0, 3), target(b, [0, 0], [0, 0], 0, 3)
    for sections, targets in [([a], [two]), ([a], [one, one]), ([a, b], [two, one])]:
        with pytest.raises(ValueError):
            resolve_selection(sections, targets)


@pytest.mark.parametrize("mode", ["edit", "ask"])
async def test_selection_endpoint_returns_a_versioned_response_without_changing_draft(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from app.api.v1.consultant import request_selection_change
    from app.schemas.consultant import SelectionAIRequest, SelectionAIResult

    value = section([{"type": "text", "text": "A precise passage"}])
    version = datetime(2026, 11, 28, tzinfo=UTC)
    draft = SimpleNamespace(sections=[value], updated_at=version)
    article = SimpleNamespace(id=uuid4(), working_title="An article")
    user = SimpleNamespace(id=uuid4())
    owned = AsyncMock(return_value=article)
    monkeypatch.setattr("app.api.v1.consultant.consultant_service.owned_article", owned)
    parse = AsyncMock(
        return_value=SimpleNamespace(output_parsed=SelectionAIResult(text="A useful response"))
    )

    class Provider:
        async def __aenter__(self):
            return SimpleNamespace(responses=SimpleNamespace(parse=parse))

        async def __aexit__(self, *_):
            return None

    monkeypatch.setattr("app.api.v1.consultant.AsyncOpenAI", lambda **_: Provider())
    db = AsyncMock()
    db.scalar.side_effect = [draft, draft]
    settings = SimpleNamespace(openai_api_key=SecretStr("test"), consultant_model="test-model")
    request = SimpleNamespace(
        headers={"if-unmodified-since": version.isoformat()},
        app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
    )
    payload = SelectionAIRequest(
        instruction="Make this clearer", mode=mode, targets=[target(value, [0, 0], [0, 0], 2, 9)]
    )
    result = await request_selection_change(article.id, payload, user, db, request)
    assert result == {
        "mode": mode,
        "text": "A useful response",
        "target_version": version.isoformat(),
    }
    assert "precise" in parse.call_args.kwargs["input"]
    assert draft.sections == [value]
    db.add.assert_not_called()
    db.commit.assert_not_called()
    assert owned.await_count == 2
