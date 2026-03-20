"""Utility functions and classes used by the pipeline.
"""

import os
import json
import cv2
import numpy as np
from pathlib import Path


class DebugFolder:
    """Helper to manage debug folder structure and save intermediate results."""

    def __init__(self, base_path="debug"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.steps = {}

    def get_step_dir(self, step_name):
        step_dir = self.base_path / step_name
        step_dir.mkdir(exist_ok=True)
        self.steps[step_name] = step_dir
        return step_dir

    def save_image(self, step_name, filename, image):
        step_dir = self.get_step_dir(step_name)
        path = step_dir / filename
        cv2.imwrite(str(path), image)
        return path

    def save_json(self, step_name, filename, data):
        step_dir = self.get_step_dir(step_name)
        path = step_dir / filename
        with open(path, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return path


# Red color detection ranges (HSV)
RED_HSV_LOWER1 = np.array([0, 100, 100])
RED_HSV_UPPER1 = np.array([10, 255, 255])
RED_HSV_LOWER2 = np.array([170, 100, 100])
RED_HSV_UPPER2 = np.array([180, 255, 255])


# minimal area to consider contour as a frame
MIN_RED_FRAME_AREA = 100


def extract_red_frame_from_template(template_path):
    """Extract red frames ROI from template image using color detection.

    Supports multiple red frames in a single template.

    Returns:
        Tuple[list, mask] or None
        list of frames (dicts with keys id, roi, area, contour)
        mask: binary mask highlighting detected red regions
    """
    template = cv2.imread(str(template_path))
    if template is None:
        print(f"Error: Cannot read template image: {template_path}")
        return None

    hsv = cv2.cvtColor(template, cv2.COLOR_BGR2HSV)
    mask1 = cv2.inRange(hsv, RED_HSV_LOWER1, RED_HSV_UPPER1)
    mask2 = cv2.inRange(hsv, RED_HSV_LOWER2, RED_HSV_UPPER2)
    mask = cv2.bitwise_or(mask1, mask2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        print("Warning: No red frame found in template image")
        return None

    red_frames = []
    for idx, contour in enumerate(contours):
        area = cv2.contourArea(contour)
        if area > MIN_RED_FRAME_AREA:
            x, y, w, h = cv2.boundingRect(contour)
            roi = (x, y, x + w, y + h)
            red_frames.append({
                "id": idx,
                "roi": roi,
                "area": float(area),
                "contour": contour,
            })
    if not red_frames:
        print("Warning: No valid red frames found in template image")
        return None

    # sort left-to-right then top-to-bottom by center (x first, then y)
    def get_center_x_y(frame):
        x1, y1, x2, y2 = frame["roi"]
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2
        return (center_x, center_y)

    red_frames.sort(key=get_center_x_y)
    for i, frame in enumerate(red_frames):
        frame["id"] = i
    return red_frames, mask


def calculate_iou(box1, box2):
    """IOU for axis-aligned boxes (x1,y1,x2,y2)."""
    x1_min, y1_min, x1_max, y1_max = box1
    x2_min, y2_min, x2_max, y2_max = box2
    xi_min = max(x1_min, x2_min)
    yi_min = max(y1_min, y2_min)
    xi_max = min(x1_max, x2_max)
    yi_max = min(y1_max, y2_max)
    if xi_max < xi_min or yi_max < yi_min:
        return 0.0
    intersection = (xi_max - xi_min) * (yi_max - yi_min)
    area1 = (x1_max - x1_min) * (y1_max - y1_min)
    area2 = (x2_max - x2_min) * (y2_max - y2_min)
    union = area1 + area2 - intersection
    return intersection / union if union > 0 else 0.0


def extract_and_deskew_screen(img, obb_points):
    """Extract and deskew rotated screen using 4 OBB points.

    Returns (deskewed_image, M, ordered_pts)
    """
    pts = np.float32(obb_points)
    # use ordering by angle or cv2.minAreaRect fallback
    center = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    sorted_idx = np.argsort(angles)
    pts = pts[sorted_idx]
    width = max(
        np.linalg.norm(pts[0] - pts[1]),
        np.linalg.norm(pts[2] - pts[3]),
    )
    height = max(
        np.linalg.norm(pts[0] - pts[3]),
        np.linalg.norm(pts[1] - pts[2]),
    )
    width, height = int(width), int(height)
    dst_pts = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    M = cv2.getPerspectiveTransform(pts, dst_pts)
    deskewed = cv2.warpPerspective(img, M, (width, height))
    return deskewed, M, pts
