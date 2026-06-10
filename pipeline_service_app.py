"""IQC Pipeline 本地微服务入口。

架构：路由层 + 流程编排层 + 算子层
  - 本文件只负责 HTTP 参数解析 / 响应组装（API 路由层）
    - services/resolver.py     按 project/device/task 匹配 routing 规则 → profile
  - services/orchestrator.py  按 profile 的 stages 线性执行
  - stages/*.py               各算子实现（可插拔）
  - services/model_registry.py 全局模型缓存（按路径去重）

启动：python pipeline_service_app.py --config service_config.json [--host 0.0.0.0] [--port 8001]

依赖：
  pip install fastapi uvicorn[standard] python-multipart

API:
  GET  /health              服务健康检查
  POST /v1/iqc/infer        上传图像 + 任务 JSON → 返回识别结果

任务 JSON（数组格式）：
    [{"project": "iqc"}, {"device": "万用表#287C#Fluke"}, {"task": "1"}]

说明：
    device 支持“设备名称#型号#厂商”，后两项可缺省。
"""

import argparse
import os
import signal
import socket
import subprocess
import time

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import JSONResponse

# 同时支持包导入和直接运行
try:
    from pipeline_IQC.utils.pipeline_config import load_config
    from pipeline_IQC.services.context import PipelineContext, NoOpDebugFolder
    from pipeline_IQC.utils.pipeline_utils import DebugFolder
    from pipeline_IQC.services.model_registry import ModelRegistry
    from pipeline_IQC.services.resolver import resolve_profile, get_all_resolved_profiles
    from pipeline_IQC.services.orchestrator import run_stages
    from pipeline_IQC.services.request_cache import (
        cache_input_image,
        cache_response_content,
        cleanup_old_request_cache,
    )
    from pipeline_IQC.stages.base import PipelineEarlyStop
    from pipeline_IQC.schemas.request import parse_task, resolve_template_path
    from pipeline_IQC.schemas.response import build_success_response, build_no_screen_response
except ImportError:
    from utils.pipeline_config import load_config
    from services.context import PipelineContext, NoOpDebugFolder
    from utils.pipeline_utils import DebugFolder
    from services.model_registry import ModelRegistry
    from services.resolver import resolve_profile, get_all_resolved_profiles
    from services.orchestrator import run_stages
    from services.request_cache import (
        cache_input_image,
        cache_response_content,
        cleanup_old_request_cache,
    )
    from stages.base import PipelineEarlyStop
    from schemas.request import parse_task, resolve_template_path
    from schemas.response import build_success_response, build_no_screen_response


# ──────────────────────────────────────────────
# 全局配置（进程级单例）
# ──────────────────────────────────────────────

_global_config: dict = {}

app = FastAPI(
    title="IQC Pipeline Service",
    description="本地微服务：上传图像 + 任务 JSON → 返回模板 ROI 识别结果",
    version="2.0.0",
)


# ──────────────────────────────────────────────
# 路由
# ──────────────────────────────────────────────

@app.get("/health", summary="服务健康检查")
async def health():
    return {"status": "ok", "mode": "service", "version": "2.0.0"}


@app.post("/v1/iqc/infer", summary="图像识别推理")
async def infer(
    request: Request,
    image: UploadFile = File(..., description="待识别的设备截图（jpg/png）"),
    task: str = Form(
        ...,
        description=(
            "任务 JSON，支持数组格式："
            '[{"project":"iqc"},{"device":"万用表#287C#Fluke"},{"task":"1"}]；'
            "device 支持 设备名称#型号#厂商（后两项可缺省）；"
            "必填字段：project, device, task"
        ),
    ),
):
    """上传一张设备图像和任务 JSON，返回模板 ROI 匹配到的识别结果。"""

    # ── 1. 解析请求 ──
    try:
        task_data = parse_task(task)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # ── 2. 路由决策：project/device/task → profile ──
    try:
        profile = resolve_profile(task_data, _global_config)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # ── 3. 定位模板（可按路由配置跳过） ──
    requires_template = bool(profile.get("requires_template", True))
    template_path = ""
    if requires_template:
        try:
            template_path = resolve_template_path(
                task_data, profile.get("templates_root", ""),
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # ── 4. 解码图像 ──
    image_bytes = await image.read()
    img_array = np.frombuffer(image_bytes, dtype=np.uint8)
    img_orig = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
    if img_orig is None:
        raise HTTPException(
            status_code=400,
            detail="Cannot decode uploaded image. Please upload a valid jpg/png file.",
        )

    # ── 4.4. 定期清理旧请求缓存（按天） ──
    if bool(_global_config.get("cache_cleanup_enabled", True)):
        retention_days = int(_global_config.get("cache_retention_days", 7))
        cleanup_old_request_cache(retention_days=retention_days)

    # ── 4.5. 缓存外部请求的输入图像 ──
    request_cache_dir = cache_input_image(img_orig, task_data, request)

    # ── 4.6. 服务端详细调试（与 batch_test 类似的阶段产物） ──
    # 默认开启；可在 service_config.json 通过 "service_debug": false 关闭。
    service_debug_enabled = bool(_global_config.get("service_debug", True))
    if service_debug_enabled and request_cache_dir is not None:
        debug_obj = DebugFolder(str(request_cache_dir / "debug"))
    else:
        debug_obj = NoOpDebugFolder()

    # ── 5. 构造上下文 & 执行流水线 ──
    ctx = PipelineContext(
        image=img_orig,
        task=task_data,
        template_path=template_path,
        cfg=profile,
        debug=debug_obj,
    )

    try:
        run_stages(ctx)
    except PipelineEarlyStop as e:
        response_content = build_no_screen_response(task_data, reason=e.reason)
        if service_debug_enabled and request_cache_dir is not None:
            debug_obj.save_json(
                "summary",
                "pipeline_results.json",
                {
                    "input_image": str(request_cache_dir / "image.jpg"),
                    "template_image": template_path,
                    "screens_detected": len(ctx.screens or []),
                    "matched_fields": len(ctx.matched or []),
                    "unmatched_fields": len(ctx.unmatched or []),
                    "unmatched_frames_info": ctx.unmatched or [],
                    "all_recognition_results": ctx.postprocess_results or ctx.recognition_results or [],
                    "postprocess": ctx.postprocess_meta or {},
                    "stopped_early": True,
                    "stop_reason": e.reason,
                },
            )
        cache_response_content(request_cache_dir, response_content, status_code=200)
        return JSONResponse(
            status_code=200,
            content=response_content,
        )
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        if service_debug_enabled and request_cache_dir is not None:
            debug_obj.save_json(
                "summary",
                "pipeline_results.json",
                {
                    "input_image": str(request_cache_dir / "image.jpg"),
                    "template_image": template_path,
                    "screens_detected": len(ctx.screens or []),
                    "matched_fields": len(ctx.matched or []),
                    "unmatched_fields": len(ctx.unmatched or []),
                    "unmatched_frames_info": ctx.unmatched or [],
                    "all_recognition_results": ctx.postprocess_results or ctx.recognition_results or [],
                    "postprocess": ctx.postprocess_meta or {},
                    "error": detail,
                },
            )
        cache_response_content(request_cache_dir, {"detail": detail}, status_code=500)
        raise HTTPException(
            status_code=500,
            detail=detail,
        )

    # ── 6. 组装响应 ──
    response_content = build_success_response(ctx, task_data)
    if service_debug_enabled and request_cache_dir is not None:
        debug_obj.save_json(
            "summary",
            "pipeline_results.json",
            {
                "input_image": str(request_cache_dir / "image.jpg"),
                "template_image": template_path,
                "screens_detected": len(ctx.screens or []),
                "matched_fields": len(ctx.matched or []),
                "unmatched_fields": len(ctx.unmatched or []),
                "unmatched_frames_info": ctx.unmatched or [],
                "all_recognition_results": ctx.postprocess_results or ctx.recognition_results or [],
                "postprocess": ctx.postprocess_meta or {},
            },
        )
    cache_response_content(request_cache_dir, response_content, status_code=200)
    return JSONResponse(content=response_content)


# ──────────────────────────────────────────────
# 启动入口
# ──────────────────────────────────────────────

def _preload_all_models(cfg: dict):
    """启动时预热所有 model_profiles 中引用的模型。"""
    global _global_config
    _global_config = cfg

    # 验证必要的配置节
    if not cfg.get("model_profiles"):
        raise RuntimeError("Config must contain 'model_profiles' dict")
    if not cfg.get("routing"):
        raise RuntimeError("Config must contain 'routing' list")
    if not cfg.get("pipelines"):
        raise RuntimeError("Config must contain 'pipelines' dict")

    # 验证 projects 中的 templates_root
    for proj_name, proj_cfg in cfg.get("projects", {}).items():
        if proj_name.startswith("_"):
            continue
        tr = proj_cfg.get("templates_root", "")
        if tr and os.path.isdir(tr):
            print(f"[Service]   project {proj_name!r}: templates_root = {tr}")
        elif tr:
            print(f"[Service]   Warning: templates_root not found for "
                  f"{proj_name!r}: {tr}")

    # 预热所有模型
    resolved = get_all_resolved_profiles(cfg)
    print(f"[Service] Preloading {len(resolved)} model profile(s): "
          f"{list(resolved.keys())}")
    for name, profile in resolved.items():
        print(f"[Service] Loading model_profile: {name!r} ...")
        ModelRegistry.preload_profile(profile)
        print(f"[Service]   model_profile {name!r} ready.")

    # 汇总
    routing_count = len(cfg.get("routing", []))
    pipeline_names = list(cfg.get("pipelines", {}).keys())
    print(f"[Service] All models loaded. "
          f"Routing rules: {routing_count}. "
          f"Pipelines: {pipeline_names}.")


def _kill_port_occupant(port: int):
    """若端口被占用则清理旧进程（TERM → wait → KILL）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("0.0.0.0", port))
        sock.close()
        return  # 端口空闲
    except OSError:
        sock.close()

    def _get_pids() -> list[int]:
        result = subprocess.run(
            ["lsof", "-ti", f":{port}"],
            capture_output=True,
            text=True,
        )
        pids: list[int] = []
        for raw_pid in result.stdout.strip().splitlines():
            try:
                pid = int(raw_pid.strip())
            except ValueError:
                continue
            if pid != os.getpid():
                pids.append(pid)
        return pids

    # 先温和退出
    pids = _get_pids()
    for pid in pids:
        print(f"[Service] Port {port} occupied by PID {pid}, sending SIGTERM ...")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    # 等待端口释放
    deadline = time.time() + 5.0
    while time.time() < deadline:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("0.0.0.0", port))
            sock.close()
            return
        except OSError:
            sock.close()
            time.sleep(0.2)

    # 仍未释放则强杀
    pids = _get_pids()
    for pid in pids:
        print(f"[Service] Port {port} still occupied by PID {pid}, sending SIGKILL ...")
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    # 最后再等一小段
    time.sleep(0.5)

    # 若依旧占用，明确报错
    result = subprocess.run(
        ["lsof", "-ti", f":{port}"],
        capture_output=True,
        text=True,
    )
    still = [x.strip() for x in result.stdout.strip().splitlines() if x.strip()]
    if still:
        raise RuntimeError(
            f"Port {port} is still occupied by PID(s): {still}. "
            f"Please clean them manually and retry."
        )


def main():
    parser = argparse.ArgumentParser(
        description="IQC Pipeline 本地微服务",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "-c", "--config",
        required=True,
        help="服务配置 JSON 文件路径",
    )
    parser.add_argument("--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("--port", type=int, default=8001, help="监听端口")
    args = parser.parse_args()

    _kill_port_occupant(args.port)

    cfg = load_config(args.config)
    _preload_all_models(cfg)

    print(f"[Service] Starting server at http://{args.host}:{args.port}")
    print(f"[Service] API docs: http://localhost:{args.port}/docs")
    try:
        # 前台阻塞运行：仅在人工 Ctrl+C 或收到终止信号时退出
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    except KeyboardInterrupt:
        print("\n[Service] KeyboardInterrupt received. Service stopped by user.")


if __name__ == "__main__":
    main()
