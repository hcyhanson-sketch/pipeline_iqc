"""Request-level caching for external API calls.

Saves every input image received from external requests to cache folder
with fine granularity (timestamp + UUID per request).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import cv2

_LOG = logging.getLogger(__name__)


def _create_cache_dir() -> Path:
    """Create cache directory in current working directory.
    
    Returns:
        Path to cache directory (created if needed)
    """
    cache_dir = Path.cwd() / "cache"
    cache_dir.mkdir(exist_ok=True, parents=True)
    return cache_dir


def cache_input_image(image_bgr, task_data: dict) -> None:
    """Cache input image from external request.
    
    Creates directory structure:
        cache/<YYYYMMDD_HHMMSS_<UUID>>/
            image.jpg       - input image
            task.json       - task metadata (project/tool/task)
    
    Args:
        image_bgr: Input image (BGR format from cv2.imdecode)
        task_data: Parsed task dict with keys: project, tool, task
    """
    try:
        cache_dir = _create_cache_dir()
        
        # Create subdirectory with timestamp and UUID for fine granularity
        now = datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        uuid_str = str(uuid4())[:8]
        request_dir = cache_dir / f"{timestamp}_{uuid_str}"
        request_dir.mkdir(exist_ok=True, parents=True)
        
        # 1. Save input image
        ok, encoded = cv2.imencode(".jpg", image_bgr)
        if ok:
            image_path = request_dir / "image.jpg"
            with open(image_path, "wb") as f:
                f.write(encoded.tobytes())
        
        # 2. Save task metadata
        task_cache = {
            "timestamp": now.isoformat(),
            "request_id": f"{timestamp}_{uuid_str}",
            "project": task_data.get("project"),
            "tool": task_data.get("tool"),
            "task": task_data.get("task"),
            "image_shape": list(image_bgr.shape) if hasattr(image_bgr, "shape") else None,
        }
        task_path = request_dir / "task.json"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(task_cache, f, indent=2, ensure_ascii=False)
        
        _LOG.info(f"Input request cached to {request_dir}")
        
    except Exception as e:
        _LOG.warning(f"Failed to cache input request: {e}")
