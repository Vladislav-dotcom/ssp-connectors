"""Optional sync run context (contextvars)."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass

_DEFAULT = "manual"


@dataclass(frozen=True)
class SyncRunContext:
    trigger: str = _DEFAULT
    triggered_from: str | None = None
    actor_username: str | None = None


_ctx: ContextVar[SyncRunContext] = ContextVar(
    "ssp_sync_run_context", default=SyncRunContext()
)


def get_sync_run_context() -> SyncRunContext:
    return _ctx.get()


def set_sync_run_context(ctx: SyncRunContext) -> None:
    _ctx.set(ctx)
