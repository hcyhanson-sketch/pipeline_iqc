"""Stage: detect screens in the original image using YOLO OBB model."""

from __future__ import annotations

import cv2
import numpy as np

try:
    from pipeline_IQC.stages.base import register
    from pipeline_IQC.services.model_registry import ModelRegistry
except ImportError:
    from stages.base import register
    from services.model_registry import ModelRegistry


@register("detect_screen")
def stage_detect_screen(ctx):
    """Detect screens → ``ctx.screens`` (list of dicts with 'points', 'confidence')."""
    yolo = ModelRegistry.get_yolo(ctx.cfg["screen_detect_model"])
    results = yolo(ctx.image, verbose=False)

    detections = []
    vis = ctx.image.copy()
    for result in results:
        xyxyxyxy = result.obb.xyxyxyxy
        confs = result.obb.conf
        for i in range(len(confs)):
            pts = np.int32(xyxyxyxy[i].cpu().numpy())
            cv2.polylines(vis, [pts], True, (0, 255, 0), 3)
            for pt in pts:
                cv2.circle(vis, tuple(pt), 5, (0, 255, 0), -1)
            cv2.putText(
                vis, f"Screen: {confs[i]:.2f}", tuple(pts[0]),
                cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2,
            )
            detections.append({
                "points": xyxyxyxy[i].cpu().numpy().tolist(),
                "confidence": float(confs[i].cpu().numpy()),
            })

    ctx.debug.save_image("01_screen_detection", "screen_detected.jpg", vis)
    ctx.debug.save_json("01_screen_detection", "detections.json", detections)
    ctx.screens = detections
