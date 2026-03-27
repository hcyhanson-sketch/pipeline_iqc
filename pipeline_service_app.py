"""IQC Pipeline 本地微服务入口。

模式：单进程同步推理（首版，单 GPU 串行，简单易控）
启动：python pipeline_service_app.py --config service_config.json [--host 0.0.0.0] [--port 8001]

依赖（首次使用前需安装，内网可用离线 wheel）：
  pip install fastapi uvicorn[standard] python-multipart

与批测试模式完全独立：
  - 不修改 pipeline_core.py / pipeline_full.py
  - 在启动时预热模型，整个进程生命周期内复用
  - 每个请求创建独立的 Pipeline 实例，共享已加载的模型对象，隔离请求状态
  - 默认关闭 debug 输出（不写中间图/日志）

API:
  GET  /health              服务健康检查
  POST /v1/iqc/infer        上传图像 + 任务 JSON → 返回识别结果

任务 JSON（新格式，数组形式，各字段顺序不限）：
  [{"project": "iqc"}, {"tool": "ZN00001232"}, {"task": "task_1"}]
  project  str  必填  项目名，如 "iqc" / "点检"（对应 config 中 projects 的 key）
  tool     str  必填  设备序列号，如 "ZN00001232"
  task     str  必填  任务序号，如 "1" 或 "task_1"

模板库约定（每个 project 独立配置 templates_root）：
  <templates_root>/devices/<tool>/task_<x>.png
"""

import os
import sys
import json
import re
import argparse
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

# 同时支持包导入和直接运行
try:
    from pipeline_IQC.pipeline_core import Pipeline
    from pipeline_IQC.pipeline_config import load_config
    from pipeline_IQC.pipeline_utils import (
        extract_and_deskew_screen,
        extract_red_frame_from_template,
    )
except ImportError:
    from pipeline_core import Pipeline
    from pipeline_config import load_config
    from pipeline_utils import (
        extract_and_deskew_screen,
        extract_red_frame_from_template,
    )

# ──────────────────────────────────────────────
# 全局状态（进程级单例，按 project 分组）
# ──────────────────────────────────────────────
_base_pipelines: dict = {}   # project → Pipeline（预热后的模型实例）
_projects_cfg: dict = {}     # project → 该项目完整配置 dict

app = FastAPI(
    title="IQC Pipeline Service",
    description="本地微服务：上传图像 + 任务 JSON → 返回模板 ROI 识别结果",
    version="1.0.0",
)


# ──────────────────────────────────────────────
# 请求/响应辅助
# ──────────────────────────────────────────────

def parse_task(task_json_str: str) -> dict:
    """解析并校验任务 JSON。

    支持新数组格式：
      [{"project": "iqc"}, {"tool": "ZN00001232"}, {"task": "task_1"}]
    也兼容旧的平铺对象格式：
      {"project": "iqc", "tool": "ZN00001232", "task": "1"}
    """
    try:
        raw = json.loads(task_json_str)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid task JSON: {e}")

    if isinstance(raw, list):
        # 数组格式：每个元素是 dict，合并成一个 flat dict
        task: dict = {}
        for item in raw:
            if not isinstance(item, dict):
                raise HTTPException(
                    status_code=400,
                    detail="task array elements must be JSON objects",
                )
            task.update(item)
    elif isinstance(raw, dict):
        task = raw
    else:
        raise HTTPException(
            status_code=400,
            detail="task must be a JSON object or an array of JSON objects",
        )

    required_fields = ["project", "tool", "task"]
    missing = [f for f in required_fields if not task.get(f)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required task fields: {missing}",
        )
    return task


def resolve_template_path(task: dict) -> str:
    """根据任务字段定位模板图像路径。

    约定：<projects[project].templates_root>/devices/<tool>/task_<x>.png
    task 字段兼容两种形式：
      - "1"      -> task_1.png
      - "task_1" -> task_1.png
    """
    project = task["project"]
    tool = task["tool"]
    task_val = str(task["task"]).strip()

    if project not in _projects_cfg:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unknown project: {project!r}. "
                f"Available projects: {list(_projects_cfg.keys())}"
            ),
        )

    templates_root = _projects_cfg[project].get("templates_root", "")
    if not templates_root:
        raise HTTPException(
            status_code=500,
            detail=f"templates_root not configured for project {project!r}",
        )

    if re.fullmatch(r"task_\d+", task_val):
        task_name = task_val
    elif re.fullmatch(r"\d+", task_val):
        task_name = f"task_{task_val}"
    else:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid task format. "
                "Expected digits like '1' or prefixed form like 'task_1'."
            ),
        )

    template_path = os.path.join(templates_root, "devices", tool, f"{task_name}.png")
    if not os.path.exists(template_path):
        raise HTTPException(
            status_code=404,
            detail=(
                f"Template not found for project={project!r}, tool={tool!r}, "
                f"task={task_val!r} (resolved as {task_name!r}). "
                f"Expected path: {template_path}"
            ),
        )
    return template_path


def _make_request_pipeline(project: str) -> Pipeline:
    """创建请求级 Pipeline，复用对应 project 预热的模型对象，隔离请求状态。"""
    if project not in _base_pipelines:
        raise HTTPException(
            status_code=400,
            detail=f"Project {project!r} not loaded. Available: {list(_base_pipelines.keys())}",
        )

    proj_cfg = _projects_cfg[project]
    req_cfg = {
        k: v for k, v in proj_cfg.items()
        if k in (
            "screen_detect_model", "det_model", "det_model_dir",
            "rec_model", "rec_model_dir", "device",
            "iou_threshold", "crop_margin",
        )
    }
    req_cfg["debug"] = False  # 服务模式不写中间文件

    base = _base_pipelines[project]
    pipe = Pipeline(req_cfg)
    # 共享已加载的模型实例，避免重复加载
    pipe.yolo = base.yolo
    pipe.det_model = base.det_model
    pipe.rec_model = base.rec_model
    pipe.run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pipe._init_debug()  # debug=False → NoOpDebugFolder
    return pipe


# ──────────────────────────────────────────────
# 路由
# ──────────────────────────────────────────────

@app.get("/health", summary="服务健康检查")
async def health():
    return {"status": "ok", "mode": "service"}


@app.post("/v1/iqc/infer", summary="图像识别推理")
async def infer(
    image: UploadFile = File(..., description="待识别的设备截图（jpg/png）"),
    task: str = Form(
        ...,
        description=(
            "任务 JSON，支持数组格式："
            '[{"project":"iqc"},{"tool":"ZN00001232"},{"task":"task_1"}]；'
            "必填字段：project, tool, task；"
            "task 支持 '1' 或 'task_1'"
        ),
    ),
):
    """上传一张设备图像和任务 JSON，返回模板 ROI 匹配到的识别结果。

    输出字段按模板 ROI 中心点从左到右、从上到下排序。
    """
    # ── 1. 解析任务 JSON ──
    task_data = parse_task(task)
    project = task_data["project"]

    # ── 2. 定位模板 ──
    template_path = resolve_template_path(task_data)

    # ── 3. 解码图像（直接从内存解码，无需落盘临时文件）──
    image_bytes = await image.read()
    img_array = np.frombuffer(image_bytes, dtype=np.uint8)
    img_orig = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
    if img_orig is None:
        raise HTTPException(
            status_code=400,
            detail="Cannot decode uploaded image. Please upload a valid jpg/png file.",
        )

    # ── 4. 创建请求级 Pipeline（按 project 选对应模型）──
    try:
        pipe = _make_request_pipeline(project)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline init failed: {e}")

    # 注入模板路径到请求级配置
    pipe.cfg["template"] = template_path

    # ── 5. 运行推理流程 ──
    try:
        # Step 1: 屏幕检测
        screens = pipe.detect_screen(img_orig)
        if not screens:
            return JSONResponse(
                status_code=200,
                content={
                    "success": False,
                    "task": task_data,
                    "error": "No screen detected in the uploaded image",
                    "fields": [],
                },
            )

        # Step 2: 最优屏幕选择 + 透视矫正
        best = pipe.select_best_screen(screens)
        deskewed, _M, _pts = extract_and_deskew_screen(img_orig, best["points"])

        # Step 3: 文本检测
        text_detections = pipe.detect_text(deskewed)

        # Step 4: ROI 匹配
        matched, unmatched = pipe.match_rois(deskewed, text_detections)

        # Step 5: 文字识别
        results = pipe.recognize_text(deskewed, matched)

        # Step 6: 后处理（实现在 Pipeline.postprocess()，service/batch test 共享）
        pipe.cfg["postprocess"] = _projects_cfg[project].get("postprocess", {})
        results, postprocess_meta = pipe.postprocess(
            results, matched, unmatched, text_detections, screens, template_path
        )
        # 在 meta 中附加服务层上下文（project/task 已在顶层响应字段中）
        postprocess_meta["project"] = project
        postprocess_meta["task"] = task_data

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"{type(e).__name__}: {e}",
        )

    # ── 6. 组装响应 ──
    # results 已按模板 ROI 排序（左→右, 上→下），直接输出
    fields = [
        {
            "field_id": r["field_id"],
            "recognized_text": r["recognized_text"],
            "confidence": round(float(r["confidence"]), 4),
            "iou_with_template": round(float(r["iou_with_template"]), 4),
            "postprocess_input": r.get("postprocess_input", {}),
        }
        for r in results
    ]

    return JSONResponse(
        content={
            "success": True,
            "task": task_data,
            "fields": fields,
            "screens_detected": len(screens),
            "matched_count": len(matched),
            "unmatched_count": len(unmatched),
            "postprocess": postprocess_meta,
        }
    )


# ──────────────────────────────────────────────
# 启动入口
# ──────────────────────────────────────────────

def _preload_models(cfg: dict):
    """在服务启动时按 project 分别预热模型，避免首次请求延迟。"""
    global _base_pipelines, _projects_cfg

    projects = cfg.get("projects")
    if not projects or not isinstance(projects, dict):
        raise RuntimeError(
            "Config must contain a 'projects' dict. "
            "Example: {\"projects\": {\"iqc\": {...}, \"点检\": {...}}}"
        )

    print(f"[Service] Found {len(projects)} project(s): {list(projects.keys())}")

    for project_name, proj_cfg in projects.items():
        # 跳过注释字段
        if project_name.startswith("_"):
            continue

        print(f"[Service] Loading project: {project_name!r} ...")

        templates_root = proj_cfg.get("templates_root", "")
        if not os.path.isdir(templates_root):
            print(f"[Service] Warning: templates_root not found for {project_name!r}: {templates_root}")
        else:
            print(f"[Service]   templates_root : {templates_root}")

        _projects_cfg[project_name] = proj_cfg

        pipe = Pipeline(proj_cfg)
        pipe._get_yolo()
        pipe._get_det_model()
        pipe._get_rec_model()
        _base_pipelines[project_name] = pipe

        print(f"[Service] Project {project_name!r} ready.")

    print(f"[Service] All {len(_base_pipelines)} project(s) loaded.")


def main():
    parser = argparse.ArgumentParser(
        description="IQC Pipeline 本地微服务",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "-c", "--config",
        required=True,
        help="服务配置 JSON 文件路径（包含模型路径、templates_root 等）",
    )
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=8001, help="监听端口")
    args = parser.parse_args()

    cfg = load_config(args.config)
    _preload_models(cfg)

    print(f"[Service] Starting server at http://{args.host}:{args.port}")
    print(f"[Service] API docs: http://localhost:{args.port}/docs")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
