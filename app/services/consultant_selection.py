"""Resolve exact editor ranges against the owned, versioned draft.

Offsets use UTF-16 code units, matching Lexical and browser selections.
Runtime Lexical node keys never cross the API boundary.
"""

from __future__ import annotations

import json
from typing import Any

from app.schemas.consultant import SelectionTarget


def utf16_slice(text: str, start: int, end: int) -> str:
    encoded = text.encode("utf-16-le")
    if not 0 <= start <= end <= len(encoded) // 2:
        raise ValueError("Selection offsets are outside the text")
    try:
        return encoded[start * 2 : end * 2].decode("utf-16-le")
    except UnicodeDecodeError as exc:
        raise ValueError("Selection splits a Unicode character") from exc


def text_leaves(node: dict[str, Any], path: list[int]) -> list[tuple[list[int], str]]:
    if node.get("type") == "text":
        return [(path, node.get("text", ""))]
    if node.get("type") == "linebreak":
        return [(path, "\n")]
    return [
        leaf
        for index, child in enumerate(node.get("children", []))
        for leaf in text_leaves(child, [*path, index])
    ]


def resolve_selection(sections: list[dict[str, Any]], targets: list[SelectionTarget]) -> str:
    selected_passages: list[str] = []
    previous_section_index = -1
    for target in targets:
        section_index = next(
            (
                section_index
                for section_index, section in enumerate(sections)
                if str(section["id"]) == str(target.section_id)
            ),
            -1,
        )
        if section_index <= previous_section_index:
            raise ValueError("Select sections once, in document order")
        previous_section_index = section_index
        root = json.loads(sections[section_index]["editor_state"])["root"]
        leaves = text_leaves(root, [])
        start_leaf_index = next(
            (
                leaf_index
                for leaf_index, (leaf_path, _) in enumerate(leaves)
                if leaf_path == target.start.path
            ),
            -1,
        )
        end_leaf_index = next(
            (
                leaf_index
                for leaf_index, (leaf_path, _) in enumerate(leaves)
                if leaf_path == target.end.path
            ),
            -1,
        )
        if start_leaf_index < 0 or end_leaf_index < start_leaf_index:
            raise ValueError("The selected passage no longer exists")
        passage_fragments: list[str] = []
        previous_block = target.start.path[0]
        for leaf_index in range(start_leaf_index, end_leaf_index + 1):
            path, text = leaves[leaf_index]
            if path[0] != previous_block:
                passage_fragments.append("\n\n")
            previous_block = path[0]
            text_utf16_length = len(text.encode("utf-16-le")) // 2
            passage_fragments.append(
                utf16_slice(
                    text,
                    target.start.offset if leaf_index == start_leaf_index else 0,
                    target.end.offset if leaf_index == end_leaf_index else text_utf16_length,
                )
            )
        selected_passages.append("".join(passage_fragments))
    selected_text = "\n\n".join(selected_passages)
    if not selected_text.strip() or len(selected_text) > 20000:
        raise ValueError("Select between 1 and 20,000 characters")
    return selected_text
