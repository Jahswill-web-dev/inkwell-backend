import json
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from app.prompts.registry import PROMPT_REGISTRY

ROOT = Path(__file__).parent


class Check(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str = Field(pattern=r"^(?:TEC|ESS)-\d{3}$")
    name: str
    category: str
    required_capabilities: tuple[str, ...]
    enabled: bool
    instruction: str


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    instructions: str
    checks: tuple[Check, ...]


@cache
def catalogue(prompt_id: str) -> tuple[Check, ...]:
    path = PROMPT_REGISTRY[prompt_id].catalogue
    if not path:
        return ()
    checks = TypeAdapter(tuple[Check, ...]).validate_json((ROOT / path).read_bytes())
    if len({c.id for c in checks}) != len(checks):
        raise ValueError("Duplicate technical check ID")
    return checks


@lru_cache(maxsize=64)
def load_prompt(prompt_id: str, capabilities: frozenset[str]) -> Prompt:
    spec = PROMPT_REGISTRY[prompt_id]
    checks = tuple(
        c
        for c in catalogue(prompt_id)
        if c.enabled and capabilities.issuperset(c.required_capabilities)
    )
    sections = [
        (ROOT / path).read_text(encoding="utf8").strip() for path in (spec.file, *spec.shared)
    ]
    if checks:
        sections.append(
            "Enabled technical checks:\n" + json.dumps([c.model_dump() for c in checks])
        )
    return Prompt(prompt_id, spec.version, "\n\n".join(sections), checks)
