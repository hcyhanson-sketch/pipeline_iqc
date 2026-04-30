"""Shared cache path helpers for pipeline_IQC."""

from __future__ import annotations

from pathlib import Path


CACHE_ROOT = Path(
    "/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache"
)


def get_cache_root() -> Path:
    """Return the canonical cache root and ensure it exists."""
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    return CACHE_ROOT