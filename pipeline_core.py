"""Core pipeline implementation class.

Each step of the processing pipeline is implemented as a method.  The
configuration dictionary controls paths, models, thresholds, etc.
"""

import os
import cv2
import numpy as np
from pathlib import Path
from ultralytics import YOLO
from paddleocr import TextDetection, TextRecognition
import json


# imports may be used either as part of package or when script is run directly
try:
    from pipeline_IQC.pipeline_utils import (
        DebugFolder,
        extract_red_frame_from_template,
        calculate_iou,
        extract_and_deskew_screen,
    )
except ImportError:
    # fallback to local module
    from pipeline_utils import (
        DebugFolder,
        extract_red_frame_from_template,
        calculate_iou,
        extract_and_deskew_screen,
    )


class Pipeline:
    def __init__(self, config: dict):
        self.cfg = config
        # debug folder will be initialized once input image is known
        self.debug = None
        # name of the top-level input directory (or containing folder for a file)
        self.base_name = None
        # cached model instances to avoid reloading per image
        self.yolo = None
        self.det_model = None
        self.rec_model = None

    def _get_yolo(self):
        if self.yolo is None:
            model_path = self.cfg.get("screen_detect_model")
            self.yolo = YOLO(model_path)
        return self.yolo

    def _get_det_model(self):
        if self.det_model is None:
            self.det_model = TextDetection(model_name=self.cfg.get("det_model"),
                                           device=self.cfg.get("device"))
        return self.det_model

    def _get_rec_model(self):
        if self.rec_model is None:
            self.rec_model = TextRecognition(model_name=self.cfg.get("rec_model"),
                                             model_dir=self.cfg.get("rec_model_dir"),
                                             device=self.cfg.get("device"))
        return self.rec_model

    def parse_label_file(self, label_path: str) -> dict:
        """Parse directory-level Label.txt.

        Returns mapping from relative image path -> first transcription string.
        """
        mapping = {}
        if not os.path.exists(label_path):
            return mapping
        with open(label_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = line.split('\t', 1)
                if len(parts) < 2:
                    continue
                rel = parts[0].strip()
                try:
                    annos = json.loads(parts[1])
                except Exception as e:
                    # log but continue so other lines still processed
                    print(f"Warning: could not parse JSON annotation on line '{line}': {e}")
                    continue
                if isinstance(annos, list) and annos:
                    first = annos[0]
                    text = first.get('transcription', '')
                    mapping[rel] = text
        return mapping

    def process_image(self, img_path: str):
        """Run the core pipeline on a single image and return first field text.

        Assumes template has already been resolved and parsed in cfg.
        """
        img_orig = cv2.imread(img_path)
        if img_orig is None:
            return None
        screens = self.detect_screen(img_orig)
        if not screens:
            return None
        best = self.select_best_screen(screens)
        deskewed, M, _ = extract_and_deskew_screen(img_orig, best['points'])
        self.debug.save_image('01b_deskew_screen', os.path.basename(img_path), deskewed)
        text_detections = self.detect_text(deskewed)
        matched, unmatched = self.match_rois(deskewed, text_detections)
        results = self.recognize_text(deskewed, matched)
        if results:
            return results[0].get('recognized_text')
        return None

    def _init_debug(self):
        input_img_name = Path(self.cfg.get("input", "")).stem
        debug_dir = self.cfg.get("debug_dir", "debug")
        if self.base_name:
            # base_name may already include a path separator for two levels
            base = os.path.join(debug_dir, self.base_name)
        else:
            base = debug_dir
        self.debug = DebugFolder(os.path.join(base, input_img_name))

    def run(self):
        # validate input and locate template according to input type
        input_path = self.cfg.get("input")
        if not input_path:
            raise RuntimeError("input not specified in configuration")

        input_path = os.path.abspath(input_path)
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"input not found: {input_path}")
        # record last two path components for debug subdirectory
        p = Path(input_path)
        if p.is_dir():
            parts = p.parts
        else:
            parts = p.parent.parts
        if len(parts) >= 2:
            self.base_name = os.path.join(parts[-2], parts[-1])
        elif parts:
            self.base_name = parts[-1]
        else:
            self.base_name = None

        # Determine template path
        template_path = self.cfg.get("template")
        if os.path.isfile(input_path):
            # when input is a single image, template must be provided and exist
            if not template_path:
                raise RuntimeError("input is a file — template must be specified via configuration or CLI")
            if not os.path.exists(template_path):
                raise FileNotFoundError(f"template not found: {template_path}")
            template_path = os.path.abspath(template_path)
        else:
            # input is a directory: look for template images under <input>/template
            templates_dir = os.path.join(input_path, "template")
            if not os.path.isdir(templates_dir):
                raise FileNotFoundError(f"template folder not found under input directory: {templates_dir}")
            # find files whose stem ends with ROI (case-insensitive)
            candidates = []
            for fn in os.listdir(templates_dir):
                fp = os.path.join(templates_dir, fn)
                if os.path.isfile(fp):
                    stem = os.path.splitext(fn)[0]
                    if stem.lower().endswith("roi"):
                        candidates.append(fp)
            if not candidates:
                raise FileNotFoundError(f"no template image with name ending with 'ROI' found in {templates_dir}")
            # take first candidate
            template_path = os.path.abspath(candidates[0])

        # ensure screen detection model exists
        screen_model = self.cfg.get("screen_detect_model")
        if not screen_model or not os.path.exists(screen_model):
            raise FileNotFoundError(f"screen_detect_model not found: {screen_model}")

        # Initialize debug folder now that input name is known
        self.cfg["template"] = template_path
        self._init_debug()

        # parse template early and fail fast if parsing fails
        tpl_result = extract_red_frame_from_template(template_path)
        if tpl_result is None:
            raise RuntimeError(f"failed to parse template image: {template_path}")
        # save parsed template info to cfg for later use
        self.cfg["_template_parsed"] = tpl_result

        # if input path is directory, perform batch processing
        if os.path.isdir(input_path):
            label_file = os.path.join(input_path, "Label.txt")
            labels = self.parse_label_file(label_file)
            print(f"Loaded {len(labels)} label entries from {label_file}")
            total = 0
            correct = 0
            count = 0
            for rel, gt in labels.items():
                count += 1
                print(f"[Batch] processing {count}/{len(labels)}: {rel}")
                # try original path first
                img_file = os.path.normpath(os.path.join(input_path, rel))
                if not os.path.exists(img_file):
                    # attempt to strip leading component (common when rel includes top folder)
                    if os.sep in rel:
                        stripped = rel.split(os.sep, 1)[1]
                        alt = os.path.normpath(os.path.join(input_path, stripped))
                        if os.path.exists(alt):
                            img_file = alt
                        else:
                            print(f"Warning: image not found for label entry '{rel}'")
                            continue
                    else:
                        print(f"Warning: image not found for label entry '{rel}'")
                        continue
                total += 1
                # reset debug folder per image to avoid collisions
                self.cfg["input"] = img_file
                self._init_debug()
                pred = self.process_image(img_file)
                if pred == gt:
                    correct += 1
            accuracy = correct / total if total else 0.0
            print(f"Batch accuracy: {correct}/{total} = {accuracy:.4f}")
            return {"accuracy": accuracy, "total": total, "correct": correct}

        img_orig = cv2.imread(input_path)
        if img_orig is None:
            raise RuntimeError(f"cannot read input image {input_path}")

        # step 1 detect screen
        screens = self.detect_screen(img_orig)
        if not screens:
            raise RuntimeError("no screen detected")

        # choose best screen
        best = self.select_best_screen(screens)
        deskewed, M, ordered_pts = extract_and_deskew_screen(img_orig, best["points"])
        self.debug.save_image("01b_deskew_screen", "deskewed_screen.jpg", deskewed)

        # step 2 detect text
        text_detections = self.detect_text(deskewed)

        # step 3 roi matching
        matched, unmatched = self.match_rois(deskewed, text_detections)

        # step 4 recognition
        results = self.recognize_text(deskewed, matched)

        summary = {
            "input_image": self.cfg.get("input"),
            "template_image": self.cfg.get("template"),
            "screens_detected": len(screens),
            "matched_fields": len(matched),
            "unmatched_fields": len(unmatched),
            "unmatched_frames_info": unmatched,
            "all_recognition_results": results,
        }
        self.debug.save_json("summary", "pipeline_results.json", summary)
        return summary

    def detect_screen(self, img_orig):
        print("[Step 1] Screen detection")
        yolo = self._get_yolo()
        # pass image array directly rather than filename to reduce overhead
        results = yolo(img_orig)
        detections = []
        vis = img_orig.copy()
        for result in results:
            xyxyxyxy = result.obb.xyxyxyxy
            confs = result.obb.conf
            for i in range(len(confs)):
                pts = np.int32(xyxyxyxy[i].cpu().numpy())
                cv2.polylines(vis, [pts], True, (0, 255, 0), 3)
                for pt in pts:
                    cv2.circle(vis, tuple(pt), 5, (0, 255, 0), -1)
                cv2.putText(vis, f"Screen: {confs[i]:.2f}", tuple(pts[0]),
                           cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
                detections.append({
                    "points": xyxyxyxy[i].cpu().numpy().tolist(),
                    "confidence": float(confs[i].cpu().numpy()),
                })
        self.debug.save_image("01_screen_detection", "screen_detected.jpg", vis)
        self.debug.save_json("01_screen_detection", "detections.json", detections)
        print(f"  Found {len(detections)} screen(s)")
        return detections

    def select_best_screen(self, screens):
        # choose by confidence descending
        return max(screens, key=lambda x: x.get("confidence", 0))

    def detect_text(self, deskewed):
        print("[Step 2] Text detection")
        det_model = self._get_det_model()
        # run directly on numpy array to skip disk I/O
        det_output = det_model.predict(deskewed, batch_size=1)
        detections = []
        vis = deskewed.copy()
        for res in det_output:
            for idx, poly in enumerate(res.get('dt_polys', [])):
                pts = np.int32(poly)
                cv2.polylines(vis, [pts], True, (255, 0, 0), 2)
                x1, y1 = pts[:,0].min(), pts[:,1].min()
                x2, y2 = pts[:,0].max(), pts[:,1].max()
                detections.append({"id": idx, "polygon": poly.tolist(),
                                   "bbox": [int(x1), int(y1), int(x2), int(y2)]})
                cv2.putText(vis, f"Text_{idx}", (x1, y1-5),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2)
        self.debug.save_image("02_text_detection", "text_detected.jpg", vis)
        self.debug.save_json("02_text_detection", "detections.json", detections)
        print(f"  Found {len(detections)} text region(s)")
        return detections

    def match_rois(self, deskewed, text_detections):
        print("[Step 3] ROI matching")
        template_result = extract_red_frame_from_template(self.cfg.get("template"))
        if template_result is None:
            raise RuntimeError("could not extract template ROI")
        red_frames, mask = template_result
        # save mask and annotated template
        tpl_img = cv2.imread(self.cfg.get("template"))
        self.debug.save_image("03_roi_matching", "template_mask.jpg", mask)
        for frame in red_frames:
            x1, y1, x2, y2 = frame["roi"]
            cv2.rectangle(tpl_img, (x1, y1), (x2, y2), (0,255,255), 3)
            cv2.putText(tpl_img, f"Field_{frame['id']}", (x1, y1-5),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0,255,255), 2)
        self.debug.save_image("03_roi_matching", "template_with_all_rois.jpg", tpl_img)
        # scale frames
        h_tpl, w_tpl = tpl_img.shape[:2]
        h_scr, w_scr = deskewed.shape[:2]
        scale_x = w_scr / w_tpl
        scale_y = h_scr / h_tpl
        for frame in red_frames:
            x1, y1, x2, y2 = frame["roi"]
            frame["roi_scaled"] = (int(x1*scale_x), int(y1*scale_y),
                                    int(x2*scale_x), int(y2*scale_y))
        # matching
        matched = []
        unmatched = []
        iou_thresh = self.cfg.get("iou_threshold", 0.0)
        for frame in red_frames:
            roi = frame["roi_scaled"]
            best = None
            for det in text_detections:
                iou = calculate_iou(roi, det["bbox"])
                if best is None or iou > best["iou_with_template"]:
                    best = det.copy()
                    best["iou_with_template"] = float(iou)
                    best["frame_id"] = frame["id"]
            if best and best["iou_with_template"] > iou_thresh:
                matched.append(best)
            else:
                unmatched.append({"frame_id": frame["id"], "roi": roi})
        # visualization
        vis_all = deskewed.copy()
        vis_match = deskewed.copy()
        colors = [(0,255,255),(255,255,0),(255,0,255),(0,255,0),(255,0,0)]
        for frame in red_frames:
            x1,y1,x2,y2 = frame["roi_scaled"]
            col = colors[frame["id"]%len(colors)]
            cv2.rectangle(vis_all,(x1,y1),(x2,y2),col,2)
            cv2.putText(vis_all, f"Field_{frame['id']}",(x1,y1-5),
                       cv2.FONT_HERSHEY_SIMPLEX,0.6,col,2)
        for det in matched:
            x1,y1,x2,y2 = det["bbox"]
            col = colors[det["frame_id"]%len(colors)]
            cv2.rectangle(vis_match,(x1,y1),(x2,y2),col,3)
            cv2.putText(vis_match, f"Field_{det['frame_id']}:{det['iou_with_template']:.3f}" ,
                       (x1,y1-5),cv2.FONT_HERSHEY_SIMPLEX,0.6,col,2)
        self.debug.save_image("03_roi_matching","deskewed_screen_with_all_rois.jpg",vis_all)
        self.debug.save_image("03_roi_matching","matched_results_on_deskewed.jpg",vis_match)
        self.debug.save_json("03_roi_matching","iou_results.json", matched)
        if unmatched:
            self.debug.save_json("03_roi_matching","unmatched_frames.json", unmatched)
        return matched, unmatched

    def recognize_text(self, deskewed, matched):
        print("[Step 4] Text recognition")
        rec_model = self._get_rec_model()
        results = []
        for det in matched:
            fid = det.get("frame_id", 0)
            bbox = det["bbox"]
            margin = self.cfg.get("crop_margin", 5)
            x1,y1,x2,y2 = bbox
            x1,y1 = max(0,x1-margin), max(0,y1-margin)
            x2,y2 = min(deskewed.shape[1],x2+margin), min(deskewed.shape[0],y2+margin)
            roi = deskewed[y1:y2,x1:x2].copy()
            roi_path = self.debug.save_image("04_text_recognition", f"field_{fid}_roi.jpg", roi)
            # pass array directly
            rec_output = rec_model.predict(roi, batch_size=1)
            recognized = ""
            rec_details = []
            for res in rec_output:
                data = getattr(res, 'res', res)
                if isinstance(data, dict) and 'rec_text' in data:
                    text = data.get('rec_text','')
                    conf = data.get('rec_score',0.0)
                    recognized += text
                    rec_details.append({"text":text, "confidence":float(conf)})
            vis = roi.copy()
            cv2.putText(vis, f"Field_{fid}: {recognized}", (10,30),
                       cv2.FONT_HERSHEY_SIMPLEX,1.5,(0,255,0),2)
            self.debug.save_image("04_text_recognition", f"field_{fid}_result.jpg", vis)
            results.append({
                "field_id": fid,
                "recognized_text": recognized,
                "confidence": rec_details[0]['confidence'] if rec_details else 0.0,
                "iou_with_template": det.get("iou_with_template",0),
                "details": rec_details,
            })
            print(f"    ✓ Field {fid} recognized: {recognized} (conf {results[-1]['confidence']:.4f})")
        return results
