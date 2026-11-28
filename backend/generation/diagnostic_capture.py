"""Explicit in-process diagnostics for controlled, private evaluation calls.

Nothing is captured unless a caller installs a per-task sink. The sink is
memory-only; its owner must protect and persist it, and must not expose it via
an unauthenticated endpoint. Captured messages can contain private documents.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict, is_dataclass

_sink = ContextVar("documind_diagnostic_sink", default=None)


def enabled():
    return _sink.get() is not None


@contextmanager
def capture_into(events: list):
    """Capture this context's events, including those of child async tasks."""
    token = _sink.set(events)
    try:
        yield
    finally:
        _sink.reset(token)


def record(stage: str, **data):
    sink = _sink.get()
    if sink is not None:
        sink.append({"stage": stage, **deepcopy(data)})


def sources(values):
    if _sink.get() is None:
        return None
    return [asdict(value) if is_dataclass(value) else repr(value) for value in values]
