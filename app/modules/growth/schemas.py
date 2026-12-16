from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type Topic = Literal[
    "on_page",
    "missing_answer",
    "internal_link",
    "decline",
    "overlap",
    "commercial_page",
    "image",
    "structured_data",
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Options(Strict):
    use_search_console: bool = False
    auto_research: bool = False
    paid_keyword: str | None = Field(default=None, min_length=1, max_length=80)
    location: Literal[2840, 2826, 2124, 2036, 2276, 2356] = 2840
    language: Literal["en", "de"] = "en"


class Signal(Strict):
    topic: Topic
    pages: list[str]
    source: str
    observation: str


class Plan(Strict):
    inspect: list[str] = Field(max_length=8)


class Advice(Strict):
    evidence_id: str
    priority: Literal["high", "medium", "low"]
    title: str = Field(min_length=1, max_length=100)
    action: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=300)
    verify: str = Field(min_length=1, max_length=240)


class Review(Strict):
    suggestions: list[Advice] = Field(max_length=8)
