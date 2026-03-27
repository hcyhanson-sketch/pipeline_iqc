"""Stage: detect text regions on the deskewed screen image."""

from __future__ import annotations

import cv2
import numpy as np

try:
    from pipeline_IQC.stages.base import register
    from pipeline_IQC.services.model_registry import ModelRegistry
except ImportError:
    from stages.base import register
    from services.model_registry import ModelRegistry


@register("detect_text")
def stage_detect_text(ctx):
    """Run text detection → ``ctx.text_detections`` (list of dicts with bbox)."""
    det = ModelRegistry.get_det(
        ctx.cfg.get("det_model", ""),
        ctx.cfg.get("det_model_dir", ""),
        ctx.cfg.get("device", "cpu"),
    )
    det_output = det.predict(ctx.deskewed, batch_size=1)

    detections = []
    vis = ctx.deskewed.copy()
    for res in det_output:
        for idx, poly in enumerate(res.get("dt_polys", [])):
            pts = np.int32(poly)
            cv2.polylines(vis, [pts], True, (255, 0, 0), 2)
            x1, y1 = int(pts[:, 0].min()), int(pts[:, 1].min())
            x2, y2 = int(pts[:, 0].max()), int(pts[:, 1].max())
            detections.append({
                "id": idx,
                "polygon": poly.tolist(),
                "bbox": [x1, y1, x2, y2],
            })
            cv2.putText(
                vis, f"Text_{idx}", (x1, y1 - 5),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2,
            )

    ctx.debug.save_image("02_text_detection", "text_detected.jpg", vis)
    ctx.debug.save_json("02_text_detection", "detections.json", detections)
    ctx.text_detections = detections
