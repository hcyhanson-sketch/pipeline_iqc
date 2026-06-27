"""Global model cache — load once, share across requests and projects.

Models are keyed by their unique identity (type + paths/params).
Multiple projects or routing profiles referencing the same model path
reuse one instance, saving GPU memory.
"""

from __future__ import annotations

import os
import threading
from typing import Any


class ModelRegistry:
    """Thread-safe global model cache (singleton-style via class methods)."""

    _lock = threading.Lock()
    _yolo_cache: dict[str, Any] = {}
    _det_cache: dict[tuple, Any] = {}
    _rec_cache: dict[tuple, Any] = {}

    # ── YOLO (screen detection) ──

    @classmethod
    def get_yolo(cls, model_path: str):
        """Get or load a YOLO model by weight path."""
        if not model_path:
            raise ValueError(
                "screen_detect_model is empty. Please provide a concrete weight file path, "
                "e.g. /path/to/weights/best.pt"
            )
        if os.path.isdir(model_path):
            raise ValueError(
                "screen_detect_model points to a directory, not a model file: "
                f"{model_path}. Please specify a concrete file, e.g. .../weights/best.pt"
            )
        if not os.path.isfile(model_path):
            raise FileNotFoundError(
                "screen_detect_model file not found: "
                f"{model_path}. Please provide a valid file path (e.g. .../weights/best.pt)"
            )

        with cls._lock:
            if model_path not in cls._yolo_cache:
                from ultralytics import YOLO
                print(f"  [ModelRegistry] Loading YOLO: {model_path}")
                cls._yolo_cache[model_path] = YOLO(model_path)
            return cls._yolo_cache[model_path]

    # ── PaddleOCR TextDetection ──

    @classmethod
    def get_det(cls, model_name: str, model_dir: str, device: str):
        """Get or load a PaddleOCR TextDetection model."""
        key = (model_name, model_dir, device)
        with cls._lock:
            if key not in cls._det_cache:
                from paddleocr import TextDetection
                print(f"  [ModelRegistry] Loading TextDetection: "
                      f"{model_name} dir={model_dir} device={device}")
                if model_dir:
                    cls._det_cache[key] = TextDetection(
                        model_name=model_name, model_dir=model_dir, device=device,
                    )
                else:
                    cls._det_cache[key] = TextDetection(
                        model_name=model_name, device=device,
                    )
            return cls._det_cache[key]

    # ── PaddleOCR TextRecognition ──

    @classmethod
    def get_rec(cls, model_name: str, model_dir: str, device: str):
        """Get or load a PaddleOCR TextRecognition model."""
        key = (model_name, model_dir, device)
        with cls._lock:
            if key not in cls._rec_cache:
                from paddleocr import TextRecognition
                print(f"  [ModelRegistry] Loading TextRecognition: "
                      f"{model_name} dir={model_dir} device={device}")
                cls._rec_cache[key] = TextRecognition(
                    model_name=model_name, model_dir=model_dir, device=device,
                )
            return cls._rec_cache[key]

    # ── Preload ──

    @classmethod
    def preload_profile(cls, profile: dict):
        """Eagerly load all models referenced by a resolved model profile."""
        device = profile.get("device", "cpu")
        cls.get_yolo(profile["screen_detect_model"])
        cls.get_det(
            profile.get("det_model", ""),
            profile.get("det_model_dir", ""),
            device,
        )
        cls.get_rec(
            profile.get("rec_model", ""),
            profile.get("rec_model_dir", ""),
            device,
        )

    @classmethod
    def clear(cls):
        """Release all cached models (mainly for testing)."""
        with cls._lock:
            cls._yolo_cache.clear()
            cls._det_cache.clear()
            cls._rec_cache.clear()
