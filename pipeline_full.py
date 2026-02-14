# pipeline_full.py - 完整的 Pipeline 脚本

"""
Complete Pipeline for Screen Detection -> Text Detection -> ROI Matching -> Text Recognition

Steps:
  1. Screen detection using YOLO-OBB
  2. Text region detection on screen using PaddleOCR
  3. ROI matching with template image (max IOU with red frame)
  4. Text recognition on matched region
  
All intermediate results saved to debug/<step_name>/ folders.
"""

import os
import json
import cv2
import numpy as np
import argparse
from pathlib import Path
from ultralytics import YOLO
from paddleocr import TextDetection, TextRecognition


class DebugFolder:
    """Helper to manage debug folder structure."""
    def __init__(self, base_path="debug"):
        self.base_path = Path(base_path)
        self.base_path.mkdir(exist_ok=True)
        self.steps = {}
    
    def get_step_dir(self, step_name):
        """Get or create a debug folder for a step."""
        step_dir = self.base_path / step_name
        step_dir.mkdir(exist_ok=True)
        self.steps[step_name] = step_dir
        return step_dir
    
    def save_image(self, step_name, filename, image):
        """Save image to step folder."""
        step_dir = self.get_step_dir(step_name)
        path = step_dir / filename
        cv2.imwrite(str(path), image)
        return path
    
    def save_json(self, step_name, filename, data):
        """Save JSON to step folder."""
        step_dir = self.get_step_dir(step_name)
        path = step_dir / filename
        with open(path, 'w') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return path


def extract_red_frame_from_template(template_path):
    """
    Extract red frames ROI from template image using color detection.
    Supports multiple red frames in a single template.
    
    Returns:
        List of (roi, mask) tuples, where roi = (x1, y1, x2, y2)
        Returns None if no red frames found
    """
    template = cv2.imread(str(template_path))
    if template is None:
        print(f"Error: Cannot read template image: {template_path}")
        return None
    
    # Convert to HSV for better red color detection
    hsv = cv2.cvtColor(template, cv2.COLOR_BGR2HSV)
    
    # Define red color range in HSV
    lower_red1 = np.array([0, 100, 100])
    upper_red1 = np.array([10, 255, 255])
    lower_red2 = np.array([170, 100, 100])
    upper_red2 = np.array([180, 255, 255])
    
    # Create mask
    mask1 = cv2.inRange(hsv, lower_red1, upper_red1)
    mask2 = cv2.inRange(hsv, lower_red2, upper_red2)
    mask = cv2.bitwise_or(mask1, mask2)
    
    # Find contours
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    if not contours:
        print("Warning: No red frame found in template image")
        return None
    
    # Extract all red frames (multiple support)
    red_frames = []
    for idx, contour in enumerate(contours):
        area = cv2.contourArea(contour)
        # Filter out very small contours (noise)
        if area > 100:
            x, y, w, h = cv2.boundingRect(contour)
            roi = (x, y, x + w, y + h)  # (x1, y1, x2, y2)
            red_frames.append({
                "id": idx,
                "roi": roi,
                "area": float(area),
                "contour": contour
            })
    
    if not red_frames:
        print("Warning: No valid red frames found in template image")
        return None
    
    # Sort by center position: top-to-bottom, then left-to-right
    def get_center_y_x(frame):
        x1, y1, x2, y2 = frame["roi"]
        center_y = (y1 + y2) / 2
        center_x = (x1 + x2) / 2
        return (center_y, center_x)
    
    red_frames.sort(key=get_center_y_x)
    for i, frame in enumerate(red_frames):
        frame["id"] = i  # Re-index after sorting
        x1, y1, x2, y2 = frame["roi"]
        center_y, center_x = get_center_y_x(frame)
        print(f"Template red frame {i}: {frame['roi']} (center: ({center_x:.0f}, {center_y:.0f}), area: {frame['area']:.0f})")
    
    return red_frames, mask


def calculate_iou(box1, box2):
    """Calculate IOU between two boxes in format (x1, y1, x2, y2)."""
    x1_min, y1_min, x1_max, y1_max = box1
    x2_min, y2_min, x2_max, y2_max = box2
    
    # Calculate intersection
    xi_min = max(x1_min, x2_min)
    yi_min = max(y1_min, y2_min)
    xi_max = min(x1_max, x2_max)
    yi_max = min(y1_max, y2_max)
    
    if xi_max < xi_min or yi_max < yi_min:
        return 0.0
    
    intersection = (xi_max - xi_min) * (yi_max - yi_min)
    
    # Calculate union
    area1 = (x1_max - x1_min) * (y1_max - y1_min)
    area2 = (x2_max - x2_min) * (y2_max - y2_min)
    union = area1 + area2 - intersection
    
    return intersection / union if union > 0 else 0.0


def extract_and_deskew_screen(img, obb_points):
    """
    Extract and deskew screen region from rotated bounding box.
    Args:
        img: Original image
        obb_points: 4 points of rotated bounding box [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
    Returns:
        deskewed_img: Perspective-corrected screen image
        M: Transformation matrix for coordinate mapping
    """
    pts = np.float32(obb_points)
    
    # Sort points to ensure correct order: top-left, top-right, bottom-right, bottom-left
    # Calculate center
    center = pts.mean(axis=0)
    # Calculate angle from center
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    sorted_idx = np.argsort(angles)
    pts = pts[sorted_idx]
    
    # Get width and height of the screen
    width = max(
        np.linalg.norm(pts[0] - pts[1]),
        np.linalg.norm(pts[2] - pts[3])
    )
    height = max(
        np.linalg.norm(pts[0] - pts[3]),
        np.linalg.norm(pts[1] - pts[2])
    )
    
    width, height = int(width), int(height)
    
    # Destination points for perspective transform
    dst_pts = np.float32([
        [0, 0],
        [width, 0],
        [width, height],
        [0, height]
    ])
    
    # Get perspective transformation matrix
    M = cv2.getPerspectiveTransform(pts, dst_pts)
    
    # Apply perspective transform
    deskewed_img = cv2.warpPerspective(img, M, (width, height))
    
    return deskewed_img, M, pts


def main():
    # ============================================
    # Parse command line arguments
    # ============================================
    parser = argparse.ArgumentParser(
        description='Pipeline: Screen Detection -> Text Detection -> ROI Matching -> Text Recognition',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''Examples:
  # Use default paths
  python pipeline_full.py
  
  # Specify custom input image
  python pipeline_full.py --input /path/to/image.jpg
  
  # Specify both input and template
  python pipeline_full.py --input image.jpg --template template.png
  
  # Specify output debug folder
  python pipeline_full.py --input image.jpg --debug-dir my_debug
  
  # Use YOLO model at custom path
  python pipeline_full.py --input image.jpg --model /path/to/model.pt
'''
    )
    
    parser.add_argument(
        '--input', '-i',
        type=str,
        default='/home/hanchuanyi/workspace/IQC/pipeline_models/yolo_obb_screen/datasets/test_images/膜厚测试仪/Image_20260108112001133.jpg',
        help='Input image path (default: example image)'
    )
    
    parser.add_argument(
        '--template', '-t',
        type=str,
        default='/home/hanchuanyi/workspace/IQC/pipeline_models/datasets/modual_image/膜厚测试仪_3_ROI.png',
        help='Template image path with ROI (default: 膜厚测试仪_ROI.png)'
    )
    
    parser.add_argument(
        '--model', '-m',
        type=str,
        default='/home/hanchuanyi/workspace/IQC/pipeline_models/yolo_obb_screen/runs/obb/train/weights/best.pt',
        help='YOLO model path (default: trained model)'
    )
    
    parser.add_argument(
        '--debug-dir', '-d',
        type=str,
        default='debug',
        help='Debug output directory (default: debug)'
    )
    
    parser.add_argument(
        '--det-model',
        type=str,
        default='PP-OCRv5_server_det',
        help='Text detection model name (default: PP-OCRv5_server_det)'
    )
    
    parser.add_argument(
        '--rec-model',
        type=str,
        default='PP-OCRv5_server_rec',
        help='Text recognition model name (default: PP-OCRv5_server_rec)'
    )
    
    parser.add_argument(
        '--device',
        type=str,
        default='gpu:0',
        help='Device for inference (default: gpu:0)'
    )
    
    args = parser.parse_args()
    
    # Validate input paths
    if not os.path.exists(args.input):
        print(f"Error: Input image not found: {args.input}")
        return
    
    if not os.path.exists(args.template):
        print(f"Error: Template image not found: {args.template}")
        return
    
    if not os.path.exists(args.model):
        print(f"Error: YOLO model not found: {args.model}")
        return
    
    # Create debug folder with input image name as subdirectory
    input_img_name = Path(args.input).stem
    debug_subdir = os.path.join(args.debug_dir, input_img_name)
    debug = DebugFolder(debug_subdir)
    
    # ============================================
    # 1. Screen Detection (YOLO-OBB)
    # ============================================
    print("\n[Step 1] Screen Detection with YOLO-OBB")
    print(f"  Loading YOLO model from: {args.model}")
    yolo_model = YOLO(args.model)
    
    print(f"  Processing input image: {args.input}")
    results = yolo_model(args.input)
    img_original = cv2.imread(args.input)
    h_orig, w_orig = img_original.shape[:2]
    
    screen_detections = []
    for result in results:
        xyxyxyxy = result.obb.xyxyxyxy
        confs = result.obb.conf
        
        # Draw detections
        img_vis = img_original.copy()
        for i in range(len(confs)):
            pts = np.int32(xyxyxyxy[i].cpu().numpy())
            cv2.polylines(img_vis, [pts], True, (0, 255, 0), 3)
            for pt in pts:
                cv2.circle(img_vis, tuple(pt), 5, (0, 255, 0), -1)
            cv2.putText(img_vis, f"Screen: {confs[i]:.2f}", tuple(pts[0]),
                       cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            
            # Store detection
            screen_detections.append({
                "points": xyxyxyxy[i].cpu().numpy().tolist(),
                "confidence": float(confs[i].cpu().numpy())
            })
        
        debug.save_image("01_screen_detection", "screen_detected.jpg", img_vis)
        debug.save_json("01_screen_detection", "detections.json", screen_detections)
    
    print(f"  Found {len(screen_detections)} screen(s)")
    
    # ============================================
    # 1b. Deskew Screen (Transform rotated box to upright)
    # ============================================
    print("\n[Step 1b] Deskewing Screen Image")
    if screen_detections:
        best_screen_idx = 0  # Use the first detected screen
        obb_points = screen_detections[best_screen_idx]["points"]
        
        print(f"  Deskewing screen at points: {obb_points}")
        deskewed_screen, transform_matrix, sorted_pts = extract_and_deskew_screen(img_original, obb_points)
        
        debug.save_image("01b_deskew_screen", "deskewed_screen.jpg", deskewed_screen)
        
        h_screen, w_screen = deskewed_screen.shape[:2]
        print(f"  Deskewed screen size: {w_screen}x{h_screen}")
        
        # Use deskewed screen for further processing
        img_working = deskewed_screen
    else:
        print("  Error: No screen detected!")
        return
    
    # ============================================
    # 2. Text Detection on Deskewed Screen (PaddleOCR)
    # ============================================
    print("\n[Step 2] Text Detection on Deskewed Screen")
    print(f"  Loading text detection model: {args.det_model}")
    text_det_model = TextDetection(model_name=args.det_model, device=args.device)
    text_detections = []
    
    # Save deskewed screen temporarily for text detection
    temp_screen_path = os.path.join(debug.get_step_dir("02_text_detection"), "temp_screen.jpg")
    cv2.imwrite(temp_screen_path, img_working)
    
    # Detect text on deskewed screen image
    det_output = text_det_model.predict(temp_screen_path, batch_size=1)
    img_text_vis = img_working.copy()
    
    for res in det_output:
        # Extract text regions
        for idx, poly in enumerate(res['dt_polys']):
            poly_pts = np.int32(poly)
            cv2.polylines(img_text_vis, [poly_pts], True, (255, 0, 0), 2)
            # Get bounding box
            x_coords = poly_pts[:, 0]
            y_coords = poly_pts[:, 1]
            x1, x2 = x_coords.min(), x_coords.max()
            y1, y2 = y_coords.min(), y_coords.max()
            
            text_detections.append({
                "id": idx,
                "polygon": poly.tolist(),
                "bbox": [int(x1), int(y1), int(x2), int(y2)]
            })
            
            cv2.putText(img_text_vis, f"Text_{idx}", (x1, y1-5),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2)
    
    debug.save_image("02_text_detection", "text_detected.jpg", img_text_vis)
    debug.save_json("02_text_detection", "detections.json", text_detections)
    print(f"  Found {len(text_detections)} text region(s)")
    
    # ============================================
    # 3. ROI Matching with Template (on deskewed screen)
    # ============================================
    print("\n[Step 3] ROI Matching with Template")
    print(f"  Loading template image: {args.template}")
    
    # Extract red frames from template (support multiple frames)
    template_result = extract_red_frame_from_template(args.template)
    if template_result is None:
        print("  Error: Could not extract template ROI")
        return
    
    red_frames, template_mask = template_result
    
    # Save template analysis
    template_img = cv2.imread(args.template)
    h_template, w_template = template_img.shape[:2]
    debug.save_image("03_roi_matching", "template_mask.jpg", template_mask)
    
    # Draw all red frames on template for visualization
    for frame in red_frames:
        x1, y1, x2, y2 = frame["roi"]
        cv2.rectangle(template_img, (x1, y1), (x2, y2), (0, 255, 255), 3)
        cv2.putText(template_img, f"Field_{frame['id']}", (x1, y1-5),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
    debug.save_image("03_roi_matching", "template_with_all_rois.jpg", template_img)
    
    # ============================================
    # Scale red frames to match deskewed screen scale
    # ============================================
    print(f"\n  Scaling red frames from template ({w_template}x{h_template}) to deskewed screen ({w_screen}x{h_screen})")
    
    # Calculate scale factors
    scale_x = w_screen / w_template
    scale_y = h_screen / h_template
    
    # Scale all red frames
    for frame in red_frames:
        x1, y1, x2, y2 = frame["roi"]
        # Scale coordinates to deskewed screen scale
        x1_scaled = int(x1 * scale_x)
        y1_scaled = int(y1 * scale_y)
        x2_scaled = int(x2 * scale_x)
        y2_scaled = int(y2 * scale_y)
        frame["roi_scaled"] = (x1_scaled, y1_scaled, x2_scaled, y2_scaled)
        print(f"    Frame {frame['id']}: {frame['roi']} -> {frame['roi_scaled']} (scale: {scale_x:.2f}x, {scale_y:.2f}x)")
    
    # Match each red frame to text detections
    all_matched_results = []
    matched_frame_ids = set()
    unmatched_frames = []
    
    for frame in red_frames:
        # Use scaled coordinates for matching
        template_roi = frame["roi_scaled"]
        frame_id = frame["id"]
        
        print(f"\n  Matching red frame {frame_id} (scaled): {template_roi}")
        
        # Calculate IOU with all text detections
        frame_matches = []
        for det in text_detections:
            bbox = det["bbox"]
            iou = calculate_iou(template_roi, bbox)
            det_copy = det.copy()
            det_copy["iou_with_template"] = float(iou)
            det_copy["frame_id"] = frame_id
            frame_matches.append(det_copy)
        
        # Sort by IOU
        frame_matches.sort(key=lambda x: x["iou_with_template"], reverse=True)
        
        if frame_matches and frame_matches[0]["iou_with_template"] > 0.0:
            best_match_for_frame = frame_matches[0]
            all_matched_results.append(best_match_for_frame)
            matched_frame_ids.add(frame_id)
            print(f"    ✓ Matched to Text region {best_match_for_frame['id']} (IOU: {best_match_for_frame['iou_with_template']:.4f})")
        else:
            unmatched_frames.append({
                "frame_id": frame_id,
                "roi": template_roi,
                "reason": "No text detection found in this region"
            })
            print(f"    ✗ No match found! This field may be missing text detection.")
    
    # Visualize matching results on deskewed screen
    img_roi_ref = img_working.copy()
    img_match_vis = img_working.copy()
    
    # Draw all template ROIs on deskewed screen
    colors_list = [(0, 255, 255), (255, 255, 0), (255, 0, 255), (0, 255, 0), (255, 0, 0)]
    for frame in red_frames:
        # Use scaled coordinates for visualization on deskewed screen
        tx1, ty1, tx2, ty2 = frame["roi_scaled"]
        color = colors_list[frame["id"] % len(colors_list)]
        cv2.rectangle(img_roi_ref, (tx1, ty1), (tx2, ty2), color, 2)
        cv2.putText(img_roi_ref, f"Field_{frame['id']}", (tx1, ty1-5),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    debug.save_image("03_roi_matching", "deskewed_screen_with_all_rois.jpg", img_roi_ref)
    
    # Draw matched detections
    for i, det in enumerate(all_matched_results):
        bbox = det["bbox"]
        x1, y1, x2, y2 = bbox
        frame_id = det.get("frame_id", 0)
        color = colors_list[frame_id % len(colors_list)]
        cv2.rectangle(img_match_vis, (x1, y1), (x2, y2), color, 3)
        cv2.putText(img_match_vis, f"Field_{frame_id}: {det['iou_with_template']:.3f}", (x1, y1-5),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    
    debug.save_image("03_roi_matching", "matched_results_on_deskewed.jpg", img_match_vis)
    debug.save_json("03_roi_matching", "iou_results.json", all_matched_results)
    
    # Save unmatched frames information
    if unmatched_frames:
        print(f"\n  ⚠ WARNING: {len(unmatched_frames)} red frame(s) have NO matching text detection:")
        for uf in unmatched_frames:
            print(f"    - Field {uf['frame_id']}: {uf['roi']}")
        debug.save_json("03_roi_matching", "unmatched_frames.json", unmatched_frames)
    else:
        print(f"\n  ✓ All {len(red_frames)} red frame(s) have matching text detection!")
    
    # ============================================
    # 4. Text Recognition on All Matched Regions
    # ============================================
    print("\n[Step 4] Text Recognition on All Matched Fields")
    if not all_matched_results:
        print("  Error: No matching text region found for any red frame!")
        return
    
    print(f"  Loading text recognition model: {args.rec_model}")
    text_rec_model = TextRecognition(model_name=args.rec_model, device=args.device)
    
    # Process each matched result
    all_recognition_results = []
    for match_idx, best_match in enumerate(all_matched_results):
        frame_id = best_match.get("frame_id", match_idx)
        print(f"\n  [Field {frame_id}] Processing matched text region {best_match['id']}")
        
        # Crop region from matched detection (on deskewed screen)
        bbox = best_match["bbox"]
        x1, y1, x2, y2 = bbox
        # Expand region slightly for better recognition
        margin = 5
        x1, y1 = max(0, x1 - margin), max(0, y1 - margin)
        x2, y2 = min(w_screen, x2 + margin), min(h_screen, y2 + margin)
        
        roi_img = img_working[y1:y2, x1:x2].copy()
        
        # Save cropped region with field ID
        roi_path = debug.save_image("04_text_recognition", f"field_{frame_id}_roi.jpg", roi_img)
        
        # Recognize text
        rec_output = text_rec_model.predict(input=str(roi_path), batch_size=1)
        
        recognized_text = ""
        rec_results = []
        for res in rec_output:
            # Handle different PaddleOCR output formats
            texts_data = None
            if hasattr(res, 'texts'):
                texts_data = res.texts
            elif isinstance(res, dict) and 'texts' in res:
                texts_data = res['texts']
            elif isinstance(res, dict) and 'rec_text' in res:
                # Alternative format with rec_text field
                texts_data = [(res['rec_text'], res.get('rec_score', 0.0))]
            
            if texts_data:
                for idx, item in enumerate(texts_data):
                    # Handle both tuple format (text, conf) and dict format
                    if isinstance(item, (tuple, list)) and len(item) >= 2:
                        text, conf = item[0], item[1]
                    elif isinstance(item, dict):
                        text = item.get('text', '')
                        conf = item.get('confidence', item.get('conf', 0.0))
                    else:
                        text = str(item)
                        conf = 0.0
                    
                    recognized_text += text
                    rec_results.append({
                        "text": text,
                        "confidence": float(conf)
                    })
        
        # Visualize recognized text
        img_rec_vis = roi_img.copy()
        cv2.putText(img_rec_vis, f"Field_{frame_id}: {recognized_text}", (10, 30),
                   cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 255, 0), 2)
        debug.save_image("04_text_recognition", f"field_{frame_id}_result.jpg", img_rec_vis)
        
        # Store result
        field_result = {
            "field_id": frame_id,
            "text_region_id": best_match['id'],
            "recognized_text": recognized_text,
            "confidence": float(rec_results[0]["confidence"]) if rec_results else 0.0,
            "iou_with_template": best_match.get("iou_with_template", 0.0),
            "details": rec_results
        }
        all_recognition_results.append(field_result)
        print(f"    ✓ Recognized: {recognized_text} (confidence: {field_result['confidence']:.4f})")
    
    # Save all recognition results
    debug.save_json("04_text_recognition", "all_fields_results.json", all_recognition_results)
    
    # ============================================
    # Final Summary
    # ============================================
    print("\n[Final Result - All Fields]")
    for field_result in all_recognition_results:
        print(f"  Field {field_result['field_id']}: {field_result['recognized_text']} (confidence: {field_result['confidence']:.4f})")
    
    if unmatched_frames:
        print(f"\n⚠️  WARNING: {len(unmatched_frames)} field(s) missing text detection:")
        for uf in unmatched_frames:
            print(f"   - Field {uf['frame_id']} at {uf['roi']}")
    
    summary = {
        "input_image": args.input,
        "template_image": args.template,
        "debug_directory": debug_subdir,
        "screens_detected": len(screen_detections),
        "red_frames_in_template": len(red_frames),
        "text_regions_detected": len(text_detections),
        "matched_fields": len(all_matched_results),
        "unmatched_fields": len(unmatched_frames),
        "unmatched_frames_info": unmatched_frames,
        "all_recognition_results": all_recognition_results
    }
    
    debug.save_json("summary", "pipeline_results.json", summary)
    print(f"\n✓ All results saved to {debug_subdir}/ folder")


if __name__ == "__main__":
    main()