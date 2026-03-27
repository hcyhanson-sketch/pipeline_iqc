"""Stage registry and base protocol.

Every stage is a plain function with signature::

    def stage(ctx: PipelineContext) -> None

Stages read from and write to *ctx*; they must NOT return a value.

Usage::

    @register("detect_screen")
    def stage_detect_screen(ctx):
        ...
"""

from __future__ import annotations

from typing import Callable


# ── Global registry ──

STAGE_REGISTRY: dict[str, Callable] = {}


def register(name: str):
    """Decorator that registers a stage function under *name*."""
    def decorator(fn: Callable) -> Callable:
        if name in STAGE_REGISTRY:
            raise RuntimeError(f"Stage {name!r} already registered")
        STAGE_REGISTRY[name] = fn
        return fn
    return decorator


class PipelineEarlyStop(Exception):
    """Raised by a stage to signal the pipeline should stop early.

    This is **not** an error — it means a required intermediate result
    (e.g. screen detection) is empty, so downstream stages cannot run.
    """

    def __init__(self, reason: str, step: str = ""):
        self.reason = reason
        self.step = step
        super().__init__(reason)
