"""Stage: crop matched ROIs and run text recognition."""

from __future__ import annotations

import cv2

try:
    from pipeline_IQC.stages.base import register
    from pipeline_IQC.services.model_registry import ModelRegistry
except ImportError:
    from stages.base import register
    from services.model_registry import ModelRegistry


@register("recognize_text")
def stage_recognize_text(ctx):
    """Recognize text in matched ROI crops → ``ctx.recognition_results``."""
    rec = ModelRegistry.get_rec(
        ctx.cfg.get("rec_model", ""),
        ctx.cfg.get("rec_model_dir", ""),
        ctx.cfg.get("device", "cpu"),
    )
    margin = ctx.cfg.get("crop_margin", 5)
    results = []

    # Candidate regions priority:
    # 1) full deskewed image (for template-free digital-meter mode)
    # 2) template-matched boxes (legacy standard mode)
    # 3) text detections (template-free fallback mode)
    if bool(ctx.cfg.get("recognize_full_deskew", False)):
        candidates = [{
            "frame_id": 0,
            "bbox": [0, 0, int(ctx.deskewed.shape[1]), int(ctx.deskewed.shape[0])],
            "iou_with_template": 1.0,
        }]
    elif ctx.matched:
        candidates = list(ctx.matched)
    else:
        candidates = []
        for i, det in enumerate(ctx.text_detections or []):
            item = det.copy()
            item.setdefault("frame_id", i)
            item.setdefault("iou_with_template", 1.0)
            candidates.append(item)

    for det in candidates:
        fid = det.get("frame_id", 0)
        x1, y1, x2, y2 = det["bbox"]
        x1, y1 = max(0, x1 - margin), max(0, y1 - margin)
        x2 = min(ctx.deskewed.shape[1], x2 + margin)
        y2 = min(ctx.deskewed.shape[0], y2 + margin)
        roi = ctx.deskewed[y1:y2, x1:x2].copy()

        ctx.debug.save_image("04_text_recognition", f"field_{fid}_roi.jpg", roi)

        # run recognition
        rec_output = rec.predict(roi, batch_size=1)
        recognized = ""
        rec_details = []
        for res in rec_output:
            data = getattr(res, "res", res)
            if isinstance(data, dict) and "rec_text" in data:
                text = data.get("rec_text", "")
                conf = data.get("rec_score", 0.0)
                recognized += text
                rec_details.append({"text": text, "confidence": float(conf)})

        # debug visualization: recognized text (green top) + ground truth (red bottom)
        vis = roi.copy()
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale, thickness = 1.5, 2

        disp_text = recognized if recognized else ""
        (w_t, h_t), _ = cv2.getTextSize(disp_text, font, scale, thickness)
        cv2.putText(
            vis, disp_text,
            (max(0, (vis.shape[1] - w_t) // 2), h_t + 10),
            font, scale, (0, 255, 0), thickness,
        )

        gt_label = ctx.ground_truth if ctx.ground_truth else "N/A"
        (w_l, h_l), _ = cv2.getTextSize(gt_label, font, scale, thickness)
        cv2.putText(
            vis, gt_label,
            (max(0, (vis.shape[1] - w_l) // 2), vis.shape[0] - 10),
            font, scale, (0, 0, 255), thickness,
        )
        ctx.debug.save_image("04_text_recognition", f"field_{fid}_result.jpg", vis)

        results.append({
            "field_id": fid,
            "recognized_text": recognized,
            "confidence": rec_details[0]["confidence"] if rec_details else 0.0,
            "iou_with_template": det.get("iou_with_template", 0),
            "details": rec_details,
        })

    ctx.recognition_results = results
