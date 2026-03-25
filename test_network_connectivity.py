#!/usr/bin/env python3
"""独立的 IQC 服务网络通路测试脚本。

特点：
- 只依赖 Python 标准库，可放到单独环境中执行
- 默认只测试 TCP 连通性 + GET /health
- 可选测试 POST /v1/iqc/infer（需要提供图片和任务参数）

示例：
  python test_network_connectivity.py --url http://172.16.92.211:8001

  python test_network_connectivity.py \
      --url http://172.16.92.211:8001 \
      --infer \
      --image /path/to/test.jpg \
      --device-serial ZN00001232 \
      --task-serial 1 \
      --device-name "测试设备"
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import sys
import uuid
from typing import Dict, Tuple
from urllib import error, parse, request

DEFAULT_URL = "http://localhost:8001"
DEFAULT_TIMEOUT = 10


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


def infer_check(
    base_url: str,
    image_path: str,
    device_serial: str,
    task_serial: str,
    device_name: str,
    timeout: int,
) -> bool:
    print_header("[Check] POST /v1/iqc/infer")
    print(f"  Image         : {image_path}")
    print(f"  device_serial : {device_serial}")
    print(f"  task_serial   : {task_serial}")

    if not os.path.isfile(image_path):
        print(f"  Result : FAIL (image not found: {image_path})")
        return False

    task = {
        "device_serial": device_serial,
        "task_serial": task_serial,
        "device_name": device_name,
        "operator": "standalone_network_tester",
    }
    body, content_type_header = build_multipart_form(
        fields={"task": json.dumps(task, ensure_ascii=False)},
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

    print(f"  Status : {status}")
    print(f"  Body   : {text}")
    ok = 200 <= status < 300
    print(f"  Result : {'PASS' if ok else 'FAIL'}")
    return ok


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="独立的 IQC 服务网络通路测试脚本（纯标准库）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="服务地址，例如 http://172.16.92.211:8001")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="请求超时时间（秒）")
    parser.add_argument("--infer", action="store_true", help="额外测试 /v1/iqc/infer")
    parser.add_argument("--image", help="推理测试图像路径")
    parser.add_argument("--device-serial", default="ZN00001232", help="设备序列号")
    parser.add_argument("--task-serial", default="1", help="任务序号，例如 1 或 task_1")
    parser.add_argument("--device-name", default="测试设备", help="设备名称")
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
    if args.infer:
        if not args.image:
            print("\n[FAIL] --infer requires --image")
            return 2
        ok_infer = infer_check(
            base_url=base_url,
            image_path=args.image,
            device_serial=args.device_serial,
            task_serial=args.task_serial,
            device_name=args.device_name,
            timeout=max(args.timeout, 30),
        )

    print_header("[Summary]")
    print(f"  TCP      : {'PASS' if ok_tcp else 'FAIL'}")
    print(f"  /health  : {'PASS' if ok_health else 'FAIL'}")
    if args.infer:
        print(f"  /infer   : {'PASS' if ok_infer else 'FAIL'}")

    return 0 if (ok_tcp and ok_health and ok_infer) else 1


if __name__ == "__main__":
    sys.exit(main())
