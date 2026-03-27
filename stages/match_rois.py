"""Stage: match detected text regions with template ROIs using IoU."""

from __future__ import annotations

import cv2
import numpy as np

try:
    from pipeline_IQC.stages.base import register
    from pipeline_IQC.utils.pipeline_utils import (
        extract_red_frame_from_template,
        calculate_iou,
    )
except ImportError:
    from stages.base import register
    from utils.pipeline_utils import extract_red_frame_from_template, calculate_iou


@register("match_rois")
def stage_match_rois(ctx):
    """Match text detections to template ROIs → ``ctx.matched``, ``ctx.unmatched``."""
    template_result = extract_red_frame_from_template(ctx.template_path)
    if template_result is None:
        raise RuntimeError(f"Could not extract template ROI from: {ctx.template_path}")

    red_frames, mask = template_result
    tpl_img = cv2.imread(ctx.template_path)

    # debug: save mask and annotated template
    ctx.debug.save_image("03_roi_matching", "template_mask.jpg", mask)
    if tpl_img is not None:
        tpl_vis = tpl_img.copy()
        for frame in red_frames:
            x1, y1, x2, y2 = frame["roi"]
            cv2.rectangle(tpl_vis, (x1, y1), (x2, y2), (0, 255, 255), 3)
            cv2.putText(
                tpl_vis, f"Field_{frame['id']}", (x1, y1 - 5),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2,
            )
        ctx.debug.save_image("03_roi_matching", "template_with_all_rois.jpg", tpl_vis)

    # scale template ROIs to deskewed screen size
    h_tpl, w_tpl = tpl_img.shape[:2]
    h_scr, w_scr = ctx.deskewed.shape[:2]
    scale_x = w_scr / w_tpl
    scale_y = h_scr / h_tpl
    for frame in red_frames:
        x1, y1, x2, y2 = frame["roi"]
        frame["roi_scaled"] = (
            int(x1 * scale_x), int(y1 * scale_y),
            int(x2 * scale_x), int(y2 * scale_y),
        )

    # IoU matching
    iou_thresh = ctx.cfg.get("iou_threshold", 0.0)
    matched = []
    unmatched = []
    for frame in red_frames:
        roi = frame["roi_scaled"]
        best = None
        for det in (ctx.text_detections or []):
            iou = calculate_iou(roi, det["bbox"])
            if best is None or iou > best["iou_with_template"]:
                best = det.copy()
                best["iou_with_template"] = float(iou)
                best["frame_id"] = frame["id"]
        if best and best["iou_with_template"] > iou_thresh:
            matched.append(best)
        else:
            unmatched.append({"frame_id": frame["id"], "roi": roi})

    # debug visualization
    vis_all = ctx.deskewed.copy()
    vis_match = ctx.deskewed.copy()
    colors = [(0, 255, 255), (255, 255, 0), (255, 0, 255), (0, 255, 0), (255, 0, 0)]
    for frame in red_frames:
        x1, y1, x2, y2 = frame["roi_scaled"]
        col = colors[frame["id"] % len(colors)]
        cv2.rectangle(vis_all, (x1, y1), (x2, y2), col, 2)
        cv2.putText(
            vis_all, f"Field_{frame['id']}", (x1, y1 - 5),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2,
        )
    for det in matched:
        x1, y1, x2, y2 = det["bbox"]
        col = colors[det["frame_id"] % len(colors)]
        cv2.rectangle(vis_match, (x1, y1), (x2, y2), col, 3)
        cv2.putText(
            vis_match,
            f"Field_{det['frame_id']}:{det['iou_with_template']:.3f}",
            (x1, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2,
        )
    ctx.debug.save_image("03_roi_matching", "deskewed_screen_with_all_rois.jpg", vis_all)
    ctx.debug.save_image("03_roi_matching", "matched_results_on_deskewed.jpg", vis_match)
    ctx.debug.save_json("03_roi_matching", "iou_results.json", matched)
    if unmatched:
        ctx.debug.save_json("03_roi_matching", "unmatched_frames.json", unmatched)

    ctx.matched = matched
    ctx.unmatched = unmatched
