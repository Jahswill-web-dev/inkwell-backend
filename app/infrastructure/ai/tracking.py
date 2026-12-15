"""Task-local metadata only. Never persist prompts, credentials or raw model output."""

from contextvars import ContextVar
from typing import Any

type Metrics = dict[str, str | int | None]
current_review: ContextVar[Metrics | None] = ContextVar("current_review", default=None)


def record(**values: str | int | None) -> None:
    metrics = current_review.get()
    if metrics is not None:
        metrics.update(values)


def record_usage(data: Any) -> None:
    if not isinstance(data, dict):
        return
    usage = data.get("usage")
    if isinstance(data.get("model"), str):
        record(resolved_model=data["model"])
    if isinstance(usage, dict):
        for key, alias in (
            ("input_tokens", "prompt_tokens"),
            ("output_tokens", "completion_tokens"),
        ):
            count = usage.get(key, usage.get(alias))
            if isinstance(count, int):
                record(**{key: count})
