#!/usr/bin/env python3
"""独立的 IQC 服务网络通路测试脚本。

特点：
- 只依赖 Python 标准库，可放到单独环境中执行
- 默认测试 TCP 连通性 + GET /health + POST /v1/iqc/infer
- 所有参数均有默认值，直接 python test_network_connectivity.py 即可运行

示例：
  # 直接运行（使用默认参数，连接局域网服务）
  python test_network_connectivity.py

  # 指定服务地址
  python test_network_connectivity.py --url http://172.16.92.211:8002

  # 只测试连通性，跳过推理
  python test_network_connectivity.py --no-infer

  # 指定图片和任务参数（工具格式：设备名#型号#厂商，其中型号和厂商可选）
  python test_network_connectivity.py \\
      --image data/test_images/Image_1.jpg \\
    --project iqc --device "万用表#287C#Fluke" --task 1
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Tuple
from urllib import error, parse, request

DEFAULT_URL = "http://172.16.92.211:8001"
DEFAULT_TIMEOUT = 10
DEFAULT_IMAGE = "data/test_images/Image_4.jpg"
DEFAULT_PROJECT = "IQC手持设备读数识别"
DEFAULT_DEVICE = "透过率##"
DEFAULT_TASK = "1"


def print_header(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)


def parse_base_url(raw_url: str) -> Tuple[str, str, int]:
    normalized = raw_url.rstrip("/")
    parsed = parse.urlparse(normalized)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("URL must start with http:// or https://")
    if not parsed.hostname:
        raise ValueError("URL must contain a hostname")

    if parsed.port is not None:
        port = parsed.port
    else:
        port = 443 if parsed.scheme == "https" else 80
    return normalized, parsed.hostname, port


def tcp_check(host: str, port: int, timeout: int) -> bool:
    print_header(f"[Check] TCP connect  {host}:{port}")
    try:
        with socket.create_connection((host, port), timeout=timeout):
            print("  Result : PASS")
            return True
    except OSError as exc:
        print(f"  Result : FAIL ({type(exc).__name__}: {exc})")
        return False


def http_json_request(method: str, url: str, timeout: int, data=None, headers=None):
    req = request.Request(url=url, method=method, data=data, headers=headers or {})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            text = body.decode(charset, errors="replace")
            return resp.status, text
    except error.HTTPError as exc:
        body = exc.read()
        charset = exc.headers.get_content_charset() or "utf-8"
        text = body.decode(charset, errors="replace")
        return exc.code, text


def health_check(base_url: str, timeout: int) -> bool:
    print_header("[Check] GET /health")
    try:
        status, text = http_json_request("GET", f"{base_url}/health", timeout)
    except Exception as exc:
        print(f"  Result : FAIL ({type(exc).__name__}: {exc})")
        return False

    print(f"  Status : {status}")
    print(f"  Body   : {text}")
    ok = status == 200
    print(f"  Result : {'PASS' if ok else 'FAIL'}")
    return ok


def build_multipart_form(fields: Dict[str, str], file_field: str, file_path: str) -> Tuple[bytes, str]:
    boundary = f"----IQCFormBoundary{uuid.uuid4().hex}"
    chunks = []

    for key, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )

    filename = os.path.basename(file_path)
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(file_path, "rb") as file_obj:
        file_bytes = file_obj.read()

    chunks.append(f"--{boundary}\r\n".encode())
    chunks.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())

    body = b"".join(chunks)
    content_type_header = f"multipart/form-data; boundary={boundary}"
    return body, content_type_header
 

def _infer_once(base_url, image_path, project, device, task_id, timeout):
    """Single inference request with timing."""
    task_json = json.dumps(
        [{"project": project}, {"device": device}, {"task": task_id}],
        ensure_ascii=False,
    )
    body, content_type_header = build_multipart_form(
        fields={"task": task_json},
        file_field="image",
        file_path=image_path,
    )
    t0 = time.perf_counter()
    try:
        status, text = http_json_request(
            "POST",
            f"{base_url}/v1/iqc/infer",
            timeout,
            data=body,
            headers={"Content-Type": content_type_header},
        )
        dt = time.perf_counter() - t0
        ok = 200 <= status < 300
        return ok, status, dt, text
    except Exception as exc:
        dt = time.perf_counter() - t0
        return False, 0, dt, str(exc)


def _print_vl_structured_field(field: dict, idx: int) -> bool:
    """Print VL structured output when field contains `mode=vl_tables`.

    Returns True if VL structured output was printed, else False.
    """
    structured = field.get("structured_value")
    if not isinstance(structured, dict):
        return False
    if structured.get("mode") != "vl_tables":
        return False

    tables = structured.get("tables", [])
    if not isinstance(tables, list):
        tables = []

    print(f"    [{idx}] VL Tables: {len(tables)} table(s)")
    for t in tables:
        t_index = t.get("table_index")
        row_count = t.get("row_count")
        col_max = t.get("column_count_max")
        print(f"      - table[{t_index}] rows={row_count}, max_cols={col_max}")

        rows = t.get("rows", [])
        if isinstance(rows, list):
            for r in rows:
                r_index = r.get("row_index")
                cells = r.get("cells", [])
                if isinstance(cells, list):
                    print(f"        row[{r_index}] cells={cells}")

    parse_errors = structured.get("parse_errors", [])
    if isinstance(parse_errors, list) and parse_errors:
        print(f"      parse_errors: {len(parse_errors)}")
        for e in parse_errors:
            print(f"        - table[{e.get('table_index')}] {e.get('error')}")

    return True


def infer_check(
    base_url: str,
    image_path: str,
    project: str,
    device: str,
    task_id: str,
    timeout: int,
) -> bool:
    print_header("[Check] POST /v1/iqc/infer")
    print(f"  Image   : {image_path}")
    print(f"  project : {project}")
    print(f"  device  : {device}")
    print(f"  task    : {task_id}")

    if not os.path.isfile(image_path):
        print(f"  Result : FAIL (image not found: {image_path})")
        return False

    # 新 API 格式：数组形式
    task_json = json.dumps(
        [{"project": project}, {"device": device}, {"task": task_id}],
        ensure_ascii=False,
    )
    body, content_type_header = build_multipart_form(
        fields={"task": task_json},
        file_field="image",
        file_path=image_path,
    )

    try:
        status, text = http_json_request(
            "POST",
            f"{base_url}/v1/iqc/infer",
            timeout,
            data=body,
            headers={"Content-Type": content_type_header},
        )
    except Exception as exc:
        print(f"  Result : FAIL ({type(exc).__name__}: {exc})")
        return False

    ok = 200 <= status < 300
    if ok:
        try:
            resp_json = json.loads(text)
            success = resp_json.get("success", False)
            fields = resp_json.get("fields", [])
            context = resp_json.get("postprocess", {}).get("context_summary", {})
            
            print(f"  Status  : {status}")
            print(f"  Success : {success}")
            print(f"  Fields  : {len(fields)} recognized")
            
            # 输出识别的内容
            if fields:
                for idx, field in enumerate(fields):
                    # 优先展示 VL 结构化输出
                    if _print_vl_structured_field(field, idx):
                        continue

                    text_val = field.get("recognized_text", "")
                    conf = field.get("confidence", 0)
                    print(f"    [{idx}] Text: '{text_val}' (Confidence: {conf:.2%})")
            
            print(f"  Matched : {context.get('matched_count', 0)}/{context.get('screens_count', 0)} screens")
            if context.get('template_path'):
                print(f"  Template: {context.get('template_path')}")
        except json.JSONDecodeError:
            print(f"  Status : {status}")
            print(f"  Body   : {text[:200]}...")
    else:
        print(f"  Status : {status}")
        print(f"  Error  : {text[:300]}...")
    
    print(f"  Result : {'PASS' if ok else 'FAIL'}")
    return ok


def concurrency_check(
    base_url: str,
    image_path: str,
    project: str,
    device: str,
    task_id: str,
    timeout: int,
    concurrency: int,
    total_requests: int,
) -> bool:
    """Concurrent load test mode."""
    print_header("[Check] Concurrency /v1/iqc/infer")
    print(f"  Concurrency   : {concurrency}")
    print(f"  Total Requests: {total_requests}")

    if not os.path.isfile(image_path):
        print(f"  Result : FAIL (image not found: {image_path})")
        return False

    latencies = []
    ok_count = 0
    status_count = {}
    t_begin = time.perf_counter()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [
            executor.submit(
                _infer_once, base_url, image_path, project, device, task_id, timeout
            )
            for _ in range(total_requests)
        ]
        
        for f in as_completed(futures):
            ok, status, dt, _ = f.result()
            latencies.append(dt)
            ok_count += 1 if ok else 0
            status_count[status] = status_count.get(status, 0) + 1

    elapsed = time.perf_counter() - t_begin
    fail_count = total_requests - ok_count
    rps = total_requests / elapsed if elapsed > 0 else 0.0

    latencies.sort()
    p50 = latencies[int(len(latencies) * 0.50)] if latencies else 0
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0
    p99 = latencies[int(len(latencies) * 0.99)] if latencies else 0

    print(f"  Success/Fail  : {ok_count}/{fail_count}")
    print(f"  Status Dist   : {status_count}")
    print(f"  Total Time    : {elapsed:.2f}s")
    print(f"  Throughput    : {rps:.2f} req/s")
    print(f"  Latency       : p50={p50:.3f}s p95={p95:.3f}s p99={p99:.3f}s")
    ok = fail_count == 0
    print(f"  Result        : {'PASS' if ok else 'FAIL'}")
    return ok


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="独立的 IQC 服务网络通路测试脚本（纯标准库）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="服务地址，例如 http://172.16.92.211:8001")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="请求超时时间（秒）")
    parser.add_argument("--no-infer", action="store_true", help="跳过 /v1/iqc/infer 推理测试")
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="推理测试图像路径")
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="项目名称")
    parser.add_argument("--device", dest="device", default=DEFAULT_DEVICE, help="设备标识：设备名称#型号#厂商（后两项可缺省）")
    parser.add_argument("--tool", dest="device", help=argparse.SUPPRESS)
    parser.add_argument("--task", default=DEFAULT_TASK, help="任务序号，例如 1")
    parser.add_argument("--concurrency", type=int, default=1, help="并发数（同时飞行请求数）")
    parser.add_argument("--requests", type=int, default=1, help="总请求数")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        base_url, host, port = parse_base_url(args.url)
    except ValueError as exc:
        print(f"[FAIL] Invalid URL: {exc}")
        return 2

    print(f"Target URL : {base_url}")
    print(f"Host/Port  : {host}:{port}")
    print(f"Timeout    : {args.timeout}s")

    ok_tcp = tcp_check(host, port, args.timeout)
    ok_health = health_check(base_url, args.timeout) if ok_tcp else False

    ok_infer = True
    if not args.no_infer:
        if args.concurrency > 1 or args.requests > 1:
            ok_infer = concurrency_check(
                base_url=base_url,
                image_path=args.image,
                project=args.project,
                device=args.device,
                task_id=args.task,
                timeout=max(args.timeout, 30),
                concurrency=args.concurrency,
                total_requests=args.requests,
            )
        else:
            ok_infer = infer_check(
                base_url=base_url,
                image_path=args.image,
                project=args.project,
                device=args.device,
                task_id=args.task,
                timeout=max(args.timeout, 30),
            )

    print_header("[Summary]")
    print(f"  TCP      : {'PASS' if ok_tcp else 'FAIL'}")
    print(f"  /health  : {'PASS' if ok_health else 'FAIL'}")
    if not args.no_infer:
        print(f"  /infer   : {'PASS' if ok_infer else 'FAIL'}")

    return 0 if (ok_tcp and ok_health and ok_infer) else 1


if __name__ == "__main__":
    sys.exit(main())
