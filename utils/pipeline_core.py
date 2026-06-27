"""Core pipeline implementation class.

Each step of the processing pipeline is implemented as a method.  The
configuration dictionary controls paths, models, thresholds, etc.
"""

import os
import cv2
from pathlib import Path
import json

try:
    from pipeline_IQC.services.context import PipelineContext, NoOpDebugFolder
    from pipeline_IQC.services.resolver import resolve_profile_from_flat_cfg
    from pipeline_IQC.services.orchestrator import run_stages
    from pipeline_IQC.services.model_registry import ModelRegistry
    from pipeline_IQC.stages.base import PipelineEarlyStop
except ImportError:
    import sys as _sys
    from pathlib import Path as _Path
    _parent = str(_Path(__file__).resolve().parent.parent)
    if _parent not in _sys.path:
        _sys.path.insert(0, _parent)
    from services.context import PipelineContext, NoOpDebugFolder
    from services.resolver import resolve_profile_from_flat_cfg
    from services.orchestrator import run_stages
    from services.model_registry import ModelRegistry
    from stages.base import PipelineEarlyStop
import shutil
from datetime import datetime
from tqdm import tqdm


# imports may be used either as part of package or when script is run directly
try:
    from pipeline_IQC.utils.pipeline_utils import DebugFolder
except ImportError:
    from utils.pipeline_utils import DebugFolder


class Pipeline:
    def __init__(self, config: dict):
        self.cfg = config
        # debug folder will be initialized once input image is known
        self.debug = None
        # name of the top-level input directory (or containing folder for a file)
        self.base_name = None
        # batch processing logs
        self.batch_logs = []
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

    def _preload_models(self):
        """Eagerly load models before entering tqdm loops.

        This keeps initialization logs ordered and avoids loading messages
        being mixed into progress bar lines on the first image.
        """
        profile = resolve_profile_from_flat_cfg(self.cfg)
        ModelRegistry.preload_profile(profile)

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

        Uses the three-layer architecture (resolver → orchestrator → stages)
        internally.  ``PipelineContext`` carries all intermediate data.

        Args:
            img_path: path to image file
            gt: ground truth label for validation
        Returns:
            dict with keys recognized_text, screen_detected, text_detected,
            text_matched, text_recognized — or None on image load failure.
        """
        result = {
            "recognized_text": None,
            "screen_detected": False,
            "text_detected": False,
            "text_matched": False,
            "text_recognized": False,
        }
        img_orig = cv2.imread(img_path)
        if img_orig is None:
            return None

        profile = resolve_profile_from_flat_cfg(self.cfg)
        ctx = PipelineContext(
            image=img_orig,
            task={},
            template_path=self.cfg.get("template", ""),
            cfg=profile,
            debug=self.debug,
            ground_truth=gt,
        )

        try:
            run_stages(ctx)
        except PipelineEarlyStop:
            return result  # screen_detected stays False

        if ctx.screens:
            result["screen_detected"] = True
        if ctx.text_detections:
            result["text_detected"] = True
        if ctx.matched:
            result["text_matched"] = True
        if ctx.recognition_results:
            result["text_recognized"] = True
            out = ctx.postprocess_results or ctx.recognition_results
            result["recognized_text"] = out[0].get("recognized_text") if out else None
        return result

    def _init_debug(self):
        if not self._is_debug_enabled():
            self.debug = NoOpDebugFolder()
            return
        input_img_name = Path(self.cfg.get("input", "")).stem
        output_dir = self.cfg.get("output", "output")
        output_with_ts = self._insert_timestamp_after_first_debug(output_dir)
        # Batch mode: write debug artifacts directly under correct/
        # and move to error/ only when prediction fails.
        self.debug = DebugFolder(os.path.join(output_with_ts, "correct", input_img_name))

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
        if not screen_model:
            raise FileNotFoundError("screen_detect_model is empty")
        if not os.path.isfile(screen_model):
            if os.path.isdir(screen_model):
                raise FileNotFoundError(
                    "screen_detect_model must be a file path, got directory: "
                    f"{screen_model}. Please specify .../weights/best.pt"
                )
            raise FileNotFoundError(f"screen_detect_model file not found: {screen_model}")

        # Initialize debug folder now that input name is known
        self.cfg["input"] = input_path
        self.cfg["output"] = output_dir
        self.cfg["template"] = template_path
        self._print_model_info()
        self._preload_models()
        self._init_debug()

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

        # Execute pipeline stages via orchestrator
        profile = resolve_profile_from_flat_cfg(self.cfg)
        ctx = PipelineContext(
            image=img_orig,
            task={},
            template_path=template_path,
            cfg=profile,
            debug=self.debug,
        )

        try:
            run_stages(ctx)
        except PipelineEarlyStop as e:
            raise RuntimeError(e.reason)

        summary = {
            "input_image": self.cfg.get("input"),
            "template_image": self.cfg.get("template"),
            "screens_detected": len(ctx.screens or []),
            "matched_fields": len(ctx.matched or []),
            "unmatched_fields": len(ctx.unmatched or []),
            "unmatched_frames_info": ctx.unmatched or [],
            "all_recognition_results": ctx.postprocess_results or ctx.recognition_results or [],
            "postprocess": ctx.postprocess_meta or {},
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
