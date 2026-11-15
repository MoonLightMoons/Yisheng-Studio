"""Context-local, synchronous, nonfatal execution logging facade.

Adapters must register decrypted secrets before emitting any event. Arbitrary
payloads belong in body, never metadata. No transport or retries live here.
"""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic
from uuid import uuid4

from ..domain.node_execution import NodeExecutionCancelled

_context = ContextVar("execution_log_context", default=None)


@contextmanager
def bind_run(writer):
    token = _context.set({"writer": writer})
    try:
        yield writer
    finally:
        _context.reset(token)


@contextmanager
def bind_node(node_id, node_type=None):
    context = _context.get()
    token = _context.set({**(context or {}), "node_id": node_id, "node_type": node_type})
    try:
        yield
    finally:
        _context.reset(token)


def register_secrets(*values):
    context = _context.get()
    if context and context.get("writer"):
        context["writer"].register_secrets(*values)


def emit(event, *, level="info", body=None, **metadata):
    context = _context.get()
    if context and context.get("writer"):
        fields = {key: value for key, value in context.items() if key != "writer"}
        fields.update(metadata)
        return context["writer"].emit(event, level=level, body=body, **fields)
    return None


class Span:
    """Mutable finish metadata; response events remain immediate and independent."""

    def __init__(self, call_id):
        self.call_id = call_id
        self.metadata = {}
        self.body = None

    def update(self, **metadata):
        self.metadata.update(metadata)
        return self

    def set_body(self, body):
        self.body = body
        return self


@contextmanager
def span(kind, *, level="info", body=None, **metadata):
    context = _context.get() or {}
    call_id = uuid4().hex
    fields = {**metadata, "call_id": call_id, "parent_call_id": context.get("call_id")}
    emit(f"{kind}.started", level=level, body=body, **fields)
    token = _context.set(
        {
            **context,
            **{
                key: value
                for key, value in fields.items()
                if key in {"call_id", "parent_call_id", "stage"}
            },
        }
    )
    started = monotonic()
    scope = Span(call_id)
    try:
        yield scope
    except BaseException as error:
        cancelled = isinstance(error, (asyncio.CancelledError, NodeExecutionCancelled))
        scope.update(
            outcome="cancelled" if cancelled else "failed", error_type=type(error).__name__
        )
        code = getattr(error, "code", None)
        if isinstance(code, str):
            scope.update(error_code=code)
        raise
    finally:
        outcome = scope.metadata.get("outcome", "completed")
        finish_level = (
            "warning" if outcome == "cancelled" else "error" if outcome == "failed" else level
        )
        finished = {
            **fields,
            **scope.metadata,
            "outcome": outcome,
            "duration_ms": round((monotonic() - started) * 1000, 3),
        }
        try:
            emit(f"{kind}.finished", level=finish_level, body=scope.body, **finished)
        finally:
            _context.reset(token)


def redact_registered(value):
    context = _context.get()
    if context and context.get("writer"):
        return context["writer"].clean(str(value))
    return str(value)
