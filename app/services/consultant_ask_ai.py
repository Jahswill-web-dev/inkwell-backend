"""Targeted Ask AI proposals; the saved Lexical draft remains the source of truth."""

from __future__ import annotations

import copy
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from app.schemas.consultant import (
    ArticleEditAction,
    ArticleEditPlan,
    GeneratedDraft,
    GeneratedSection,
)
from app.schemas.draft import ArticleDraftUpdate
from app.services.consultant_writer import (
    ConsultantWriter,
    _plain_editor_text,
    editor_sections,
)


class AskAIClarification(Exception):
    def __init__(self, question: str) -> None:
        self.question = question


class AskAIAccuracyError(Exception):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues


def section_text(section: dict[str, Any]) -> str:
    return _plain_editor_text(json.loads(section["editor_state"])["root"])


def outline(sections: list[dict[str, Any]], request: str = "") -> list[dict[str, str]]:
    terms = set(re.findall(r"[a-z]{4,}", request.lower()))
    section_summaries = []
    for section in sections:
        body = section_text(section)
        matches = [
            sentence.strip()
            for sentence in re.split(r"(?<=[.!?])\s+", body)
            if terms & set(re.findall(r"[a-z]{4,}", sentence.lower()))
        ]
        section_summaries.append(
            {
                "id": section["id"],
                "heading": section["title"],
                "excerpt": body[:450],
                "matching_content": " ".join(matches[:2])[:500],
            }
        )
    return section_summaries


def validate_plan(plan: ArticleEditPlan, sections: list[dict[str, Any]]) -> None:
    if plan.clarification_question:
        raise AskAIClarification(plan.clarification_question)
    if not plan.actions:
        raise AskAIClarification("Which part of the article would you like to change?")
    valid_section_ids = {section["id"] for section in sections}
    full_rewrite_actions = [action for action in plan.actions if action.kind == "full_rewrite"]
    if full_rewrite_actions and len(plan.actions) > 1:
        raise AskAIClarification(
            "Should I rewrite the whole article, or make the listed local changes?"
        )
    for action in plan.actions:
        if action.kind != "full_rewrite" and action.target_section_id not in valid_section_ids:
            raise AskAIClarification("Which section should I change? Please name its heading.")
        if action.kind == "section_move":
            if (
                action.destination_section_id not in valid_section_ids
                or action.destination_section_id == action.target_section_id
                or action.position is None
            ):
                raise AskAIClarification("Where should I move that section?")
    moved_section_ids = [
        action.target_section_id for action in plan.actions if action.kind == "section_move"
    ]
    if len(moved_section_ids) != len(set(moved_section_ids)):
        raise AskAIClarification("Where should each section end up? Please describe the order.")


def relevant_turns(
    sections: list[dict[str, Any]],
    actions: list[ArticleEditAction],
    turns: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Bound the source payload by direct overlap with the requested article change."""
    participant_turns = [turn for turn in turns if turn["speaker"] == "participant"]
    text = " ".join(
        [action.instruction for action in actions]
        + [section["title"] + " " + section_text(section)[:1000] for section in sections]
    ).lower()
    relevance_keywords = set(re.findall(r"[a-z]{4,}", text))
    ranked_participant_turns = sorted(
        participant_turns,
        key=lambda turn: len(
            relevance_keywords & set(re.findall(r"[a-z]{4,}", turn["text"].lower()))
        ),
        reverse=True,
    )
    return ranked_participant_turns[:12]


def move_sections(
    sections: list[dict[str, Any]], actions: list[ArticleEditAction]
) -> tuple[list[dict[str, Any]], bool]:
    reordered_sections = list(sections)
    moved = False
    for action in actions:
        if action.kind != "section_move":
            continue
        target = next(
            section for section in reordered_sections if section["id"] == action.target_section_id
        )
        reordered_sections.remove(target)
        destination_index = next(
            index
            for index, section in enumerate(reordered_sections)
            if section["id"] == action.destination_section_id
        )
        reordered_sections.insert(destination_index + (action.position == "after"), target)
        moved = True
    return reordered_sections, moved


def check_editor_sections(sections: list[dict[str, Any]]) -> None:
    ArticleDraftUpdate.model_validate({"sections": sections})
    for section in sections:

        def visit(node: Any) -> None:
            if not isinstance(node, dict):
                raise ValueError("Invalid editor node")
            if node.get("type") == "link":
                url = urlparse(str(node.get("url", "")))
                if url.scheme not in {"http", "https"} or not url.netloc:
                    raise ValueError("Article contains an invalid source link")
            for child in node.get("children", []):
                visit(child)

        visit(json.loads(section["editor_state"])["root"])


async def prepare_ask_ai(
    writer: ConsultantWriter,
    snapshot: dict[str, Any],
    progress: Callable[[str], Awaitable[None]],
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Return proposal sections, private candidate metadata, and updated snapshot."""
    original_sections = snapshot["base_sections"]
    assert original_sections
    started = time.perf_counter()
    await progress("plan")
    plan = await writer.plan_article_edit(
        {
            "request": snapshot["instruction"],
            "article_title": snapshot["article"]["title"],
            "outline": outline(original_sections, snapshot["instruction"]),
        }
    )
    validate_plan(plan, original_sections)
    writer.usage.setdefault("stage_seconds", {})["plan"] = round(time.perf_counter() - started, 3)

    proposed_sections, moved = move_sections(copy.deepcopy(original_sections), plan.actions)
    content_edit_actions = [
        action for action in plan.actions if action.kind in {"text_edit", "addition"}
    ]
    relevant_sections = [
        section
        for section in proposed_sections
        if section["id"] in {action.target_section_id for action in content_edit_actions}
    ]
    selected_turns = relevant_turns(relevant_sections, content_edit_actions, snapshot["turns"])
    research_needed = bool(
        re.search(
            r"\b(source|sources|citations?|research|stud(?:y|ies)|statistics?|"
            r"real.world|case stud(?:y|ies)|public example)\b",
            snapshot["instruction"],
            re.IGNORECASE,
        )
    )
    if research_needed:
        await progress("research")
        research = await writer.research(
            {
                "article": snapshot["article"],
                "instruction": snapshot["instruction"],
                "research_sections": outline(relevant_sections or proposed_sections),
            }
        )
        snapshot = {**snapshot, "external_research": research}

    generated_changed_sections: list[GeneratedSection] = []
    changed_ids: list[str] = []
    summary = ""
    if plan.actions[0].kind == "full_rewrite":
        await progress("write")
        start = time.perf_counter()
        compact = {
            "article": snapshot["article"],
            "instruction": snapshot["instruction"],
            "request_kind": "ask_ai",
            "base_sections": [
                {"title": section["title"], "text": section_text(section)}
                for section in proposed_sections
            ],
            "turns": snapshot["turns"],
            "external_research": snapshot.get("external_research"),
        }
        draft = await writer.write(compact)
        generated_changed_sections = draft.sections
        proposed_sections = editor_sections(
            draft, snapshot.get("external_research", {}).get("sources", [])
        )
        changed_ids = [section["id"] for section in proposed_sections]
        summary = draft.summary
        writer.usage.setdefault("stage_seconds", {})["write"] = round(
            time.perf_counter() - start, 3
        )
    elif content_edit_actions:
        await progress("write")
        start = time.perf_counter()
        edit_targets = []
        for section in relevant_sections:
            index = next(
                i for i, item in enumerate(proposed_sections) if item["id"] == section["id"]
            )
            edit_targets.append(
                {
                    "section_index": index,
                    "section_id": section["id"],
                    "heading": section["title"],
                    "content": section_text(section),
                    "actions": [
                        action.model_dump()
                        for action in content_edit_actions
                        if action.target_section_id == section["id"]
                    ],
                    "neighbors": [
                        outline(proposed_sections)[i]
                        for i in (index - 1, index + 1)
                        if 0 <= i < len(proposed_sections)
                    ],
                }
            )
        edits = await writer.edit_article_sections(
            {
                "request": snapshot["instruction"],
                "article": snapshot["article"],
                "outline": [
                    {"id": section["id"], "heading": section["title"]}
                    for section in proposed_sections
                ],
                "targets": edit_targets,
                "participant_turns": selected_turns,
                "external_research": snapshot.get("external_research"),
            }
        )
        indices = [repair.section_index for repair in edits.repairs]
        expected = {target["section_index"] for target in edit_targets}
        if len(indices) != len(expected) or set(indices) != expected:
            raise AskAIAccuracyError(["The edit did not return every requested section."])
        for repair in edits.repairs:
            changed_section = repair.section
            generated_changed_sections.append(changed_section)
            generated = editor_sections(
                GeneratedDraft(title="", sections=[changed_section], gaps=[]),
                snapshot.get("external_research", {}).get("sources", []),
            )[0]
            existing_section = proposed_sections[repair.section_index]
            proposed_sections[repair.section_index] = {
                **existing_section,
                "title": generated["title"],
                "editor_state": generated["editor_state"],
            }
            changed_ids.append(existing_section["id"])
        summary = edits.summary
        writer.usage.setdefault("stage_seconds", {})["write"] = round(
            time.perf_counter() - start, 3
        )

    await progress("saving")
    check_editor_sections(proposed_sections)

    if not summary:
        summary = "Moved the requested section." if moved else "Updated the requested section."
    elif moved:
        summary = f"{summary} Reordered the requested sections."
    if proposed_sections == original_sections:
        raise AskAIClarification(
            "I couldn't make a supported change. Could you add more detail to your request?"
        )
    candidate: dict[str, Any] = {
        "summary": summary,
        "plan": plan.model_dump(),
        "changed_section_ids": changed_ids,
    }
    candidate["findings"] = []
    return proposed_sections, candidate, snapshot
