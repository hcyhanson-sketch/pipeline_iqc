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

任务 JSON 字段（可扩展，额外字段原样保留）：
  device_serial  str  必填  设备序列号，如 "ZN00001232"
    task_serial    str  必填  任务序号，如 "1"（也兼容 "task_1"）
  device_name    str  可选  设备名称（便于日志/显示）

模板库约定：
    <templates_root>/devices/<device_serial>/task_<x>.png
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
# 全局状态（进程级单例）
# ──────────────────────────────────────────────
_base_pipeline: Pipeline = None   # 持有预热后的模型对象
_base_cfg: dict = {}               # 服务基础配置（模型路径、阈值等）
_templates_root: str = None        # 模板库根目录

app = FastAPI(
    title="IQC Pipeline Service",
    description="本地微服务：上传图像 + 任务 JSON → 返回模板 ROI 识别结果",
    version="1.0.0",
)


# ──────────────────────────────────────────────
# 请求/响应辅助
# ──────────────────────────────────────────────

def parse_task(task_json_str: str) -> dict:
    """解析并校验任务 JSON，保留额外字段（可扩展）。"""
    try:
        task = json.loads(task_json_str)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid task JSON: {e}")

    required_fields = ["device_serial", "task_serial"]
    missing = [f for f in required_fields if not task.get(f)]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required task fields: {missing}",
        )
    return task


def resolve_template_path(task: dict) -> str:
    """根据任务 JSON 定位模板图像路径。

    约定：<templates_root>/devices/<device_serial>/task_<x>.png
    入参兼容两种形式：
      - task_serial="1"      -> task_1.png
      - task_serial="task_1" -> task_1.png
    可在此函数中扩展更多路径解析策略（如按设备类型分组等）。
    """
    device_serial = task["device_serial"]
    task_serial = str(task["task_serial"]).strip()

    if re.fullmatch(r"task_\d+", task_serial):
        task_name = task_serial
    elif re.fullmatch(r"\d+", task_serial):
        task_name = f"task_{task_serial}"
    else:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid task_serial format. "
                "Expected digits like '1' or prefixed form like 'task_1'."
            ),
        )

    template_path = os.path.join(
        _templates_root, "devices", device_serial, f"{task_name}.png"
    )
    if not os.path.exists(template_path):
        raise HTTPException(
            status_code=404,
            detail=(
                f"Template not found for device_serial={device_serial!r}, "
                f"task_serial={task_serial!r} (resolved as {task_name!r}). "
                f"Expected path: {template_path}"
            ),
        )
    return template_path


def _make_request_pipeline() -> Pipeline:
    """创建请求级 Pipeline，复用已预热的模型对象，隔离请求状态。"""
    req_cfg = {
        # 只传模型/推理相关配置，不传 input/output（由请求级注入）
        k: v for k, v in _base_cfg.items()
        if k in (
            "screen_detect_model", "det_model", "det_model_dir",
            "rec_model", "rec_model_dir", "device",
            "iou_threshold", "crop_margin",
        )
    }
    req_cfg["debug"] = False  # 服务模式不写中间文件

    pipe = Pipeline(req_cfg)
    # 共享已加载的模型实例，避免重复加载
    pipe.yolo = _base_pipeline.yolo
    pipe.det_model = _base_pipeline.det_model
    pipe.rec_model = _base_pipeline.rec_model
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
            "任务 JSON 字符串，必填字段：device_serial, task_serial；"
            "task_serial 支持 '1' 或 'task_1'；"
            "可选字段：device_name 及其他自定义字段（原样保留在响应中）"
        ),
    ),
):
    """上传一张设备图像和任务 JSON，返回模板 ROI 匹配到的识别结果。

    输出字段按模板 ROI 中心点从左到右、从上到下排序。
    """
    # ── 1. 解析任务 JSON ──
    task_data = parse_task(task)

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

    # ── 4. 创建请求级 Pipeline ──
    try:
        pipe = _make_request_pipeline()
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
        }
    )


# ──────────────────────────────────────────────
# 启动入口
# ──────────────────────────────────────────────

def _preload_models(cfg: dict):
    """在服务启动时预热模型，避免首次请求延迟。"""
    global _base_pipeline, _base_cfg, _templates_root

    _base_cfg = cfg

    # 模板库根目录（默认为脚本同级的 templates/ 目录）
    _templates_root = cfg.get(
        "templates_root",
        str(Path(__file__).parent / "templates"),
    )
    print(f"[Service] Templates root : {_templates_root}")
    if not os.path.isdir(_templates_root):
        print(f"[Service] Warning: templates root not found: {_templates_root}")

    # 创建 Pipeline 并预热所有模型
    print("[Service] Loading models (this may take a moment)...")
    _base_pipeline = Pipeline(cfg)
    _base_pipeline._get_yolo()
    _base_pipeline._get_det_model()
    _base_pipeline._get_rec_model()
    print("[Service] Models ready.")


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
