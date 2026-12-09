"""Observable execution events (node transitions, tool calls, evaluation). These are emitted to
the UI trace panel; hidden model reasoning is never included."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

EventSink = Callable[[dict[str, Any]], Awaitable[None] | None]
_sink: ContextVar[EventSink | None] = ContextVar("event_sink", default=None)
_events: ContextVar[list[dict[str, Any]] | None] = ContextVar("events", default=None)
_t0: ContextVar[float] = ContextVar("t0", default=0.0)


def start(sink: EventSink | None) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    _sink.set(sink)
    _events.set(events)
    _t0.set(time.perf_counter())
    return events


async def emit(type_: str, **data: Any) -> None:
    event = {"type": type_, "t_ms": int((time.perf_counter() - _t0.get()) * 1000), **data}
    events = _events.get()
    if events is not None:
        events.append(event)
    sink = _sink.get()
    if sink is not None:
        res = sink(event)
        if res is not None:
            await res
