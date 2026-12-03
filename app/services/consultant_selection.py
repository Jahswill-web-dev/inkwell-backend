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
    selected: list[str] = []
    last_section = -1
    for target in targets:
        index = next(
            (i for i, s in enumerate(sections) if str(s["id"]) == str(target.section_id)), -1
        )
        if index <= last_section:
            raise ValueError("Select sections once, in document order")
        last_section = index
        root = json.loads(sections[index]["editor_state"])["root"]
        leaves = text_leaves(root, [])
        start = next((i for i, (p, _) in enumerate(leaves) if p == target.start.path), -1)
        end = next((i for i, (p, _) in enumerate(leaves) if p == target.end.path), -1)
        if start < 0 or end < start:
            raise ValueError("The selected passage no longer exists")
        parts: list[str] = []
        previous_block = target.start.path[0]
        for i in range(start, end + 1):
            path, text = leaves[i]
            if path[0] != previous_block:
                parts.append("\n\n")
            previous_block = path[0]
            length = len(text.encode("utf-16-le")) // 2
            parts.append(
                utf16_slice(
                    text,
                    target.start.offset if i == start else 0,
                    target.end.offset if i == end else length,
                )
            )
        selected.append("".join(parts))
    result = "\n\n".join(selected)
    if not result.strip() or len(result) > 20000:
        raise ValueError("Select between 1 and 20,000 characters")
    return result
