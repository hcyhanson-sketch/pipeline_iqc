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
import shutil
from datetime import datetime
from tqdm import tqdm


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
        # batch processing logs
        self.batch_logs = []
        # current ground truth for result visualization
        self._current_gt = None
        # run-level timestamp folder (YYYYMMDD_HHMMSS)
        self.run_timestamp = None
        # detailed statistics for each step
        self.stats = {
            "total_images": 0,
            "images_loaded": 0,
            "screen_detected": 0,
            "text_detected": 0,
            "text_matched": 0,
            "text_recognized": 0,
            "results_correct": 0,
        }

    def _log(self, msg: str):
        self.batch_logs.append(msg)

    def _is_debug_enabled(self) -> bool:
        return bool(self.cfg.get("debug", True))

    class _NoOpDebugFolder:
        """No-op debug folder used when debug is disabled."""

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

    def _reset_run_stats(self):
        """Reset per-run logs and statistics."""
        self.batch_logs = []
        self.stats = {
            "total_images": 0,
            "images_loaded": 0,
            "screen_detected": 0,
            "text_detected": 0,
            "text_matched": 0,
            "text_recognized": 0,
            "results_correct": 0,
        }

    def _get_yolo(self):
        if self.yolo is None:
            model_path = self.cfg.get("screen_detect_model")
            self.yolo = YOLO(model_path)
        return self.yolo

    def _get_det_model(self):
        if self.det_model is None:
            det_model_dir = self.cfg.get("det_model_dir", "")
            if det_model_dir:
                # Use custom detection model
                self.det_model = TextDetection(model_name=self.cfg.get("det_model"),
                                               model_dir=det_model_dir,
                                               device=self.cfg.get("device"))
            else:
                # Use default paddle model
                self.det_model = TextDetection(model_name=self.cfg.get("det_model"),
                                               device=self.cfg.get("device"))
        return self.det_model

    def _get_rec_model(self):
        if self.rec_model is None:
            self.rec_model = TextRecognition(model_name=self.cfg.get("rec_model"),
                                             model_dir=self.cfg.get("rec_model_dir"),
                                             device=self.cfg.get("device"))
        return self.rec_model

    def _move_debug_to_error(self):
        """Move current debug folder to error folder."""
        if not self._is_debug_enabled():
            return
        if self.debug is None or not self.debug.base_path.exists():
            return
        debug_path = self.debug.base_path
        output_dir = self.cfg.get("output", "output")
        img_name = debug_path.name
        output_with_ts = self._insert_timestamp_after_first_debug(output_dir)
        error_path = os.path.join(output_with_ts, "error", img_name)
        os.makedirs(os.path.dirname(error_path), exist_ok=True)
        if debug_path.exists():
            shutil.move(str(debug_path), error_path)

    def _insert_timestamp_after_first_debug(self, path_str: str) -> str:
        """Insert run timestamp right after the first 'debug' path segment.

        Example:
        /a/b/debug/device/subset -> /a/b/debug/YYYYMMDD_HHMMSS/device/subset
        """
        if not self.run_timestamp:
            return path_str
        p = Path(path_str)
        parts = list(p.parts)
        # If timestamp is already present anywhere in path, do not insert again.
        if self.run_timestamp in parts:
            return path_str
        try:
            idx = parts.index("debug")
        except ValueError:
            return path_str
        # avoid duplicate insertion when already inserted
        if idx + 1 < len(parts) and parts[idx + 1] == self.run_timestamp:
            return path_str
        new_parts = parts[: idx + 1] + [self.run_timestamp] + parts[idx + 1 :]
        return str(Path(*new_parts))

    def _print_model_info(self):
        """Print model names and load paths before processing."""
        det_model_name = self.cfg.get("det_model", "")
        det_model_dir = self.cfg.get("det_model_dir", "")
        rec_model_name = self.cfg.get("rec_model", "")
        rec_model_dir = self.cfg.get("rec_model_dir", "")
        screen_model = self.cfg.get("screen_detect_model", "")
        device = self.cfg.get("device", "")

        lines = [
            "Model configuration:",
            f"  Device: {device}",
            f"  Screen detect model: {screen_model}",
            f"  Text detect model: {det_model_name}",
            f"  Text detect model_dir: {det_model_dir if det_model_dir else '[default built-in model path]'}",
            f"  Text rec model: {rec_model_name}",
            f"  Text rec model_dir: {rec_model_dir}",
        ]
        for line in lines:
            print(line)
            self._log(line)

    def _save_batch_results(self, accuracy, total, correct):
        """Save final accuracy and logs to output directory."""
        output_dir = self.cfg.get("output", "output")
        output_dir = self._insert_timestamp_after_first_debug(output_dir)
        os.makedirs(output_dir, exist_ok=True)
        accuracy_path = os.path.join(output_dir, "accuracy.txt")
        with open(accuracy_path, "w", encoding="utf-8") as f:
            f.write("=== Pipeline Statistics ===\n\n")
            f.write(f"Total Images Found: {self.stats['total_images']}\n")
            f.write(f"Images Successfully Loaded: {self.stats['images_loaded']}\n")
            f.write(f"Screen Detection Success: {self.stats['screen_detected']}\n")
            f.write(f"Text Detection Success: {self.stats['text_detected']}\n")
            f.write(f"Text Matched with Template: {self.stats['text_matched']}\n")
            f.write(f"Text Recognition Success: {self.stats['text_recognized']}\n")
            f.write(f"Prediction Results Correct: {self.stats['results_correct']}\n")
            f.write(f"\n=== Final Accuracy ===\n\n")
            f.write(f"Total Processed: {total}\n")
            f.write(f"Correct: {correct}\n")
            f.write(f"Accuracy: {accuracy:.4f}\n")
        if self._is_debug_enabled():
            logs_path = os.path.join(output_dir, "batch_logs.txt")
            with open(logs_path, "w", encoding="utf-8") as f:
                for log_entry in self.batch_logs:
                    f.write(log_entry + "\n")

    def _get_timestamp_root_from_output(self, output_dir: str) -> str:
        """Get the timestamp root directory ( .../debug/<timestamp> ) from output path."""
        output_with_ts = self._insert_timestamp_after_first_debug(output_dir)
        p = Path(output_with_ts)
        parts = list(p.parts)
        if self.run_timestamp and self.run_timestamp in parts:
            idx = parts.index(self.run_timestamp)
            return str(Path(*parts[: idx + 1]))
        return str(p.parent)

    def _save_all_accuracy(self, all_results):
        """Save run-level summary file under timestamp directory.

        Only records device info and final accuracy for each batch pair.
        """
        if not all_results:
            return
        first_output = all_results[0].get("output", "")
        timestamp_root = self._get_timestamp_root_from_output(first_output)
        os.makedirs(timestamp_root, exist_ok=True)
        all_accuracy_path = os.path.join(timestamp_root, "all_accuracy.txt")

        lines = []
        for item in all_results:
            input_path = item.get("input", "")
            result = item.get("result", {}) if isinstance(item.get("result"), dict) else {}

            input_parts = Path(input_path).parts
            if len(input_parts) >= 2:
                device_info = f"{input_parts[-2]}/{input_parts[-1]}"
            elif len(input_parts) == 1:
                device_info = input_parts[-1]
            else:
                device_info = "unknown"

            accuracy = result.get("accuracy")
            total = result.get("total")
            correct = result.get("correct")
            if accuracy is not None and total is not None and correct is not None:
                final_accuracy = f"{accuracy:.4f} ({correct}/{total})"
            else:
                final_accuracy = "N/A"

            lines.append(f"设备信息: {device_info}")
            lines.append(f"最终精度: {final_accuracy}")
            lines.append("")

        with open(all_accuracy_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines).rstrip() + "\n")

    def _copy_config_to_timestamp_root(self, all_results):
        """Copy current config file to run timestamp directory."""
        if not all_results:
            return
        config_path = self.cfg.get("_config_file_path")
        if not config_path or not os.path.isfile(config_path):
            return

        first_output = all_results[0].get("output", "")
        timestamp_root = self._get_timestamp_root_from_output(first_output)
        os.makedirs(timestamp_root, exist_ok=True)

        dst_path = os.path.join(timestamp_root, os.path.basename(config_path))
        shutil.copy2(config_path, dst_path)

    def _prune_empty_dirs_up_to_debug(self, path_str: str):
        """Remove empty parent dirs up to (but excluding) the first 'debug' segment."""
        p = Path(path_str)
        # start from parent of removed path
        cur = p.parent
        while True:
            if not cur.exists() or not cur.is_dir():
                break
            if cur.name == "debug":
                break
            try:
                cur.rmdir()  # only removes empty dirs
            except OSError:
                break
            cur = cur.parent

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
                    self._log(f"Warning: could not parse JSON annotation on line '{line}': {e}")
                    continue
                if isinstance(annos, list) and annos:
                    first = annos[0]
                    text = first.get('transcription', '')
                    mapping[rel] = text
        return mapping

    def process_image(self, img_path: str, gt: str = None):
        """Run the core pipeline on a single image and return result dict.

        Args:
            img_path: path to image file
            gt: ground truth label for validation
        Returns: {"recognized_text": str, "screen_detected": bool, "text_detected": bool, 
                   "text_matched": bool, "text_recognized": bool}
        or None on failure.
        """
        result = {
            "recognized_text": None,
            "screen_detected": False,
            "text_detected": False,
            "text_matched": False,
            "text_recognized": False,
        }
        self._current_gt = gt  # Store gt for use in recognize_text
        img_orig = cv2.imread(img_path)
        if img_orig is None:
            return None
        screens = self.detect_screen(img_orig)
        if not screens:
            return result
        result["screen_detected"] = True
        best = self.select_best_screen(screens)
        deskewed, M, _ = extract_and_deskew_screen(img_orig, best['points'])
        self.debug.save_image('01b_deskew_screen', os.path.basename(img_path), deskewed)
        text_detections = self.detect_text(deskewed)
        if not text_detections:
            return result
        result["text_detected"] = True
        matched, unmatched = self.match_rois(deskewed, text_detections)
        if matched:
            result["text_matched"] = True
        results = self.recognize_text(deskewed, matched)
        if results:
            # 后处理（与 service 模式共享同一实现）
            template_path = self.cfg.get("template", "")
            results, _pp_meta = self.postprocess(
                results, matched, unmatched, text_detections, screens, template_path
            )
            result["recognized_text"] = results[0].get('recognized_text')
            result["text_recognized"] = True
        return result

    def _init_debug(self):
        if not self._is_debug_enabled():
            self.debug = self._NoOpDebugFolder()
            return
        input_img_name = Path(self.cfg.get("input", "")).stem
        output_dir = self.cfg.get("output", "output")
        output_with_ts = self._insert_timestamp_after_first_debug(output_dir)
        # Do not auto-create an extra "debug" directory level.
        # Keep per-image subfolder to avoid file name collisions in batch mode.
        self.debug = DebugFolder(os.path.join(output_with_ts, input_img_name))

    def _run_single(self, input_path: str, output_dir: str):
        """Run pipeline for one input/output pair."""
        # validate input and locate template according to input type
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

        # Clear output directory if it exists
        if os.path.exists(output_dir):
            shutil.rmtree(output_dir)
            self._log(f"Cleared existing output directory: {output_dir}")
            self._prune_empty_dirs_up_to_debug(output_dir)

        # ensure run timestamp exists (normally initialized once in run())
        if not self.run_timestamp:
            self.run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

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
        self.cfg["input"] = input_path
        self.cfg["output"] = output_dir
        self.cfg["template"] = template_path
        self._print_model_info()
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
            self._log(f"Loaded {len(labels)} label entries from {label_file}")
            self.stats["total_images"] = len(labels)
            total = 0
            correct = 0
            count = 0
            pbar = tqdm(labels.items(), total=len(labels), desc="Processing", ncols=100)
            for rel, gt in pbar:
                count += 1
                log_msg = f"[{count}/{len(labels)}] Processing: {rel}"
                self._log(log_msg)
                pbar.set_postfix_str(os.path.basename(rel))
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
                            warn_msg = f"Warning: image not found for label entry '{rel}'"
                            self._log(warn_msg)
                            continue
                    else:
                        warn_msg = f"Warning: image not found for label entry '{rel}'"
                        self._log(warn_msg)
                        continue
                self.stats["images_loaded"] += 1
                total += 1
                # reset debug folder per image to avoid collisions
                self.cfg["input"] = img_file
                self._init_debug()
                try:
                    result = self.process_image(img_file, gt=gt)
                    if result is None:
                        error_log = f"  ✗ ERROR: Failed to process image"
                        self._log(error_log)
                        self._move_debug_to_error()
                        continue
                    # Update statistics based on pipeline success at each step
                    if result["screen_detected"]:
                        self.stats["screen_detected"] += 1
                    if result["text_detected"]:
                        self.stats["text_detected"] += 1
                    if result["text_matched"]:
                        self.stats["text_matched"] += 1
                    if result["text_recognized"]:
                        self.stats["text_recognized"] += 1
                    pred = result["recognized_text"]
                    if pred == gt:
                        correct += 1
                        self.stats["results_correct"] += 1
                        result_log = f"  ✓ PASS: predicted '{pred}' matches expected '{gt}'"
                        self._log(result_log)
                    else:
                        result_log = f"  ✗ FAIL: predicted '{pred}' != expected '{gt}'"
                        self._log(result_log)
                        self._move_debug_to_error()
                except Exception as e:
                    error_log = f"  ✗ ERROR: {str(e)}"
                    self._log(error_log)
                    self._move_debug_to_error()
            pbar.close()
            accuracy = correct / total if total else 0.0
            print(f"\nCompleted: {correct}/{total} = {accuracy:.4f}")
            self._log(f"Batch accuracy: {correct}/{total} = {accuracy:.4f}")
            self._save_batch_results(accuracy, total, correct)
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

        # step 5 post-processing（与 service 模式共享同一实现）
        results, pp_meta = self.postprocess(
            results, matched, unmatched, text_detections, screens, template_path
        )

        summary = {
            "input_image": self.cfg.get("input"),
            "template_image": self.cfg.get("template"),
            "screens_detected": len(screens),
            "matched_fields": len(matched),
            "unmatched_fields": len(unmatched),
            "unmatched_frames_info": unmatched,
            "all_recognition_results": results,
            "postprocess": pp_meta,
        }
        self.debug.save_json("summary", "pipeline_results.json", summary)
        return summary

    def run(self):
        inputs_cfg = self.cfg.get("input")
        if inputs_cfg is None:
            raise RuntimeError("'input' must be provided in configuration")

        # one timestamp folder for the whole batch run
        self.run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Resolve output configuration.
        # Priority:
        # 1) legacy explicit `output`
        # 2) composed path: output_path / <timestamp> / output_name
        outputs_cfg = self.cfg.get("output")
        if outputs_cfg is None:
            output_path = self.cfg.get("output_path")
            output_name = self.cfg.get("output_name")
            if output_path is None or output_name is None:
                raise RuntimeError(
                    "Output config missing. Provide either 'output' or both 'output_path' and 'output_name'."
                )

            if isinstance(output_name, list):
                outputs_cfg = [
                    os.path.join(output_path, self.run_timestamp, str(name))
                    for name in output_name
                ]
            else:
                outputs_cfg = os.path.join(output_path, self.run_timestamp, str(output_name))

            # Keep resolved outputs in runtime config for downstream methods.
            self.cfg["output"] = outputs_cfg

        inputs = inputs_cfg if isinstance(inputs_cfg, list) else [inputs_cfg]
        outputs = outputs_cfg if isinstance(outputs_cfg, list) else [outputs_cfg]

        if len(inputs) != len(outputs):
            raise RuntimeError(
                f"input/output count mismatch: len(input)={len(inputs)} != len(output)={len(outputs)}"
            )

        all_results = []
        for idx, (input_path, output_dir) in enumerate(zip(inputs, outputs), start=1):
            print(f"\n===== Batch Pair {idx}/{len(inputs)} =====")
            print(f"input : {input_path}")
            print(f"output: {output_dir}")
            self._reset_run_stats()
            result = self._run_single(input_path=input_path, output_dir=output_dir)
            all_results.append({
                "index": idx,
                "input": input_path,
                "output": output_dir,
                "result": result,
            })

        self._save_all_accuracy(all_results)
        self._copy_config_to_timestamp_root(all_results)

        if len(all_results) == 1:
            return all_results[0]["result"]
        return all_results

    def detect_screen(self, img_orig):
        self._log("[Step 1] Screen detection")
        yolo = self._get_yolo()
        # pass image array directly rather than filename to reduce overhead
        results = yolo(img_orig, verbose=False)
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
        self._log(f"  Found {len(detections)} screen(s)")
        return detections

    def select_best_screen(self, screens):
        # choose by confidence descending
        return max(screens, key=lambda x: x.get("confidence", 0))

    def detect_text(self, deskewed):
        self._log("[Step 2] Text detection")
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
        self._log(f"  Found {len(detections)} text region(s)")
        return detections

    def match_rois(self, deskewed, text_detections):
        self._log("[Step 3] ROI matching")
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
        self._log("[Step 4] Text recognition")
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
            # draw recognized text centered at top of ROI (green)
            text = recognized if recognized is not None else ""
            font = cv2.FONT_HERSHEY_SIMPLEX
            scale = 1.5
            thickness = 2
            (w_text, h_text), _ = cv2.getTextSize(text, font, scale, thickness)
            x_text = max(0, (vis.shape[1] - w_text) // 2)
            y_text = h_text + 10  # small top margin
            cv2.putText(vis, text, (x_text, y_text), font, scale, (0,255,0), thickness)
            # draw ground truth label centered at bottom of ROI (red)
            label = self._current_gt if self._current_gt else "N/A"
            (w_label, h_label), _ = cv2.getTextSize(label, font, scale, thickness)
            x_label = max(0, (vis.shape[1] - w_label) // 2)
            y_label = vis.shape[0] - 10  # small bottom margin
            cv2.putText(vis, label, (x_label, y_label), font, scale, (0,0,255), thickness)
            self.debug.save_image("04_text_recognition", f"field_{fid}_result.jpg", vis)
            results.append({
                "field_id": fid,
                "recognized_text": recognized,
                "confidence": rec_details[0]['confidence'] if rec_details else 0.0,
                "iou_with_template": det.get("iou_with_template",0),
                "details": rec_details,
            })
            self._log(f"    ✓ Field {fid} recognized: {recognized} (conf {results[-1]['confidence']:.4f})")
        return results

    def postprocess(
        self,
        recognition_results: list,
        matched: list,
        unmatched: list,
        text_detections: list,
        screens: list,
        template_path: str,
    ) -> tuple:
        """识别结果后处理（预留正则规则扩展）。

        service 模式和 batch test 模式共享同一实现。
        后处理配置从 self.cfg.get("postprocess", {}) 读取。

        当前版本默认不改动文本，仅做"输入聚合"，把同一 field_id 的多个匹配结果
        一并带入后处理输入（为多 ROI / 多候选规则做准备）。

        Returns:
            (processed_results, meta_dict)
        """
        pp_cfg = self.cfg.get("postprocess", {}) if isinstance(self.cfg, dict) else {}
        enabled = bool(pp_cfg.get("enabled", False))
        regex_rules = pp_cfg.get("regex_rules", []) if isinstance(pp_cfg, dict) else []

        # 按 field_id 聚合匹配结果（每个元素可能包含 bbox / iou / frame_id 等）
        matched_by_field: dict = {}
        for m in matched or []:
            fid = m.get("frame_id")
            if fid is None:
                continue
            matched_by_field.setdefault(fid, []).append(m)

        # 占位：后续在这里实现正则替换/字段校验/标准化
        # 当前行为：透传识别文本，并附带用于后处理的上下文信息
        processed = []
        for r in recognition_results or []:
            fid = r.get("field_id")
            linked_matches = matched_by_field.get(fid, [])
            processed.append(
                {
                    **r,
                    "postprocess_input": {
                        "field_id": fid,
                        "matched_count": len(linked_matches),
                        "matched_items": linked_matches,  # 含 bbox 等信息
                    },
                }
            )

        meta = {
            "enabled": enabled,
            "regex_rules_count": len(regex_rules) if isinstance(regex_rules, list) else 0,
            "applied_rules": 0,
            "note": "postprocess placeholder; text unchanged",
            "context_summary": {
                "screens_count": len(screens or []),
                "text_detections_count": len(text_detections or []),
                "matched_count": len(matched or []),
                "unmatched_count": len(unmatched or []),
                "template_path": template_path,
            },
        }
        return processed, meta
