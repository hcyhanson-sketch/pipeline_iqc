"""Unified pipeline execution context.

Every stage reads from and writes to a PipelineContext instance.
Stages are fully decoupled — they communicate only through ctx fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import numpy as np


class NoOpDebugFolder:
    """No-op debug folder used when debug output is disabled (service mode)."""

    class _NoOpPath:
        def exists(self):
            return False

        @property
        def name(self):
            return ""

    def __init__(self):
        self.base_path = self._NoOpPath()

    def save_image(self, step_name, filename, image):
        return None

    def save_json(self, step_name, filename, data):
        return None


@dataclass
class PipelineContext:
    """Shared state passed through all pipeline stages."""

    # ── Inputs (required at construction) ──
    image: np.ndarray               # original image (BGR numpy array)
    task: dict                      # {"project", "device", "task", ...}
    template_path: str              # absolute path to template image
    cfg: dict                       # merged runtime config (model paths, thresholds, …)

    # ── Debug ──
    debug: Any = None               # DebugFolder or NoOpDebugFolder

    # ── Intermediate results (populated by stages) ──
    screens: Optional[list] = None
    best_screen: Optional[dict] = None
    deskewed: Optional[np.ndarray] = None
    text_detections: Optional[list] = None
    matched: Optional[list] = None
    unmatched: Optional[list] = None
    recognition_results: Optional[list] = None
    postprocess_results: Optional[list] = None
    postprocess_meta: Optional[dict] = None

    # ── Batch mode ──
    ground_truth: Optional[str] = None

    def __post_init__(self):
        if self.debug is None:
            self.debug = NoOpDebugFolder()
