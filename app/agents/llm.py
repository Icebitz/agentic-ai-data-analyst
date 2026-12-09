"""Thin Claude Messages API wrapper for bounded, single-shot structured calls (planning, judging),
with bounded retries, timeouts and usage/cost accounting."""

from __future__ import annotations

from typing import Any

import anthropic

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.retry import bounded_retry

RETRYABLE = (
    anthropic.APIConnectionError,
    anthropic.RateLimitError,
    anthropic.InternalServerError,
    anthropic.APITimeoutError,
)


def empty_usage() -> dict[str, Any]:
    return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost_usd": 0.0, "llm_calls": 0}


def add_usage(
    total: dict[str, Any], input_tokens: int, output_tokens: int, cost: float | None = None
) -> None:
    s = get_settings()
    total["input_tokens"] += input_tokens
    total["output_tokens"] += output_tokens
    total["total_tokens"] = total["input_tokens"] + total["output_tokens"]
    if cost is None:
        cost = input_tokens / 1e6 * s.price_input_per_mtok + output_tokens / 1e6 * s.price_output_per_mtok
    total["cost_usd"] = round(total["cost_usd"] + cost, 6)
    total["llm_calls"] += 1


def claude_available() -> bool:
    s = get_settings()
    return s.llm_mode == "claude" and s.anthropic_api_key is not None


@bounded_retry(*RETRYABLE, attempts=3)
async def _create(client: anthropic.AsyncAnthropic, **kwargs: Any):
    return await client.messages.create(**kwargs)


async def structured_call(
    *,
    model: str,
    system: str,
    user: str,
    tool_name: str,
    tool_description: str,
    schema: dict[str, Any],
    usage: dict[str, Any],
    max_tokens: int = 800,
) -> dict[str, Any]:
    """Force a single tool call so the model returns JSON matching `schema`."""
    s = get_settings()
    if s.anthropic_api_key is None:
        raise ProviderError("ANTHROPIC_API_KEY is not configured")
    client = anthropic.AsyncAnthropic(
        api_key=s.anthropic_api_key.get_secret_value(), timeout=60.0, max_retries=0
    )
    try:
        msg = await _create(
            client,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[{"name": tool_name, "description": tool_description, "input_schema": schema}],
            tool_choice={"type": "tool", "name": tool_name},
        )
    except anthropic.APIError as e:
        raise ProviderError("Claude API call failed", details={"error": type(e).__name__}) from e
    add_usage(usage, msg.usage.input_tokens, msg.usage.output_tokens)
    for block in msg.content:
        if block.type == "tool_use" and block.name == tool_name:
            return dict(block.input)
    raise ProviderError("Claude did not return the structured output")
