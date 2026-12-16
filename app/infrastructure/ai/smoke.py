"""Opt-in Oracle model connectivity check: python -m app.infrastructure.ai.smoke."""

from __future__ import annotations

import asyncio
import sys
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.infrastructure.ai.contracts import AIError
from app.infrastructure.ai.service import create_ai_service
from app.infrastructure.ai.tasks import AITask


class _SmokeOutput(BaseModel):
    status: Literal["ok"]


async def main() -> int:
    try:
        result = await create_ai_service(get_settings()).generate(
            task=AITask.SEO_FIX_RECOMMENDATIONS,
            instructions='Return only a JSON object with one field: {"status":"ok"}.',
            input_text="Connection check.",
            output_schema=_SmokeOutput,
        )
    except ValidationError:
        print("AI connection check failed: server configuration is invalid", file=sys.stderr)
        return 1
    except AIError as exc:
        print(f"AI connection check failed: {exc}", file=sys.stderr)
        return 1
    print(f"AI connection check passed: provider={result.provider} model={result.model}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
