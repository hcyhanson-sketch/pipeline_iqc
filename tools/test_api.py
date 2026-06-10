"""IQC Pipeline 服务测试脚本。

用法：
  # 先在另一个终端启动服务
  python pipeline_service_app.py --config service_config.json

  # 运行测试（使用默认参数）
  python test_api.py

  # 指定图像和项目/设备/任务信息
  python test_api.py --image /path/to/image.jpg \\
                     --project iqc \\
                     --device "万用表#287C#Fluke" \\
                     --task 1

  # 指定服务地址（默认 localhost:8001）
  python test_api.py --url http://192.168.1.100:8001 --image /path/to/image.jpg

测试用例说明：
  test_health()           检查服务是否正常运行
  test_infer(...)         上传图像 + 任务 JSON，打印识别结果
  test_bad_task(...)      验证缺失字段时服务返回 400
  test_missing_template() 验证模板不存在时服务返回 404
"""

import argparse
import json
import os
import sys

try:
    import requests
except ImportError:
    print("[Error] requests not installed. Run: pip install requests")
    sys.exit(1)


# ──────────────────────────────────────────────
# 配置
# ──────────────────────────────────────────────

DEFAULT_SERVICE_URL = "http://localhost:8001"
DEFAULT_IMAGE = "data/test_images/Image_4.jpg"
DEFAULT_PROJECT = "iqc"
DEFAULT_DEVICE = "万用表#"
DEFAULT_TASK = "1"
DEFAULT_DEVICE_NAME = "测试设备"


# ──────────────────────────────────────────────
# 测试函数
# ──────────────────────────────────────────────

def test_health(base_url: str):
    """测试 GET /health：服务存活检查。"""
    print("\n" + "=" * 60)
    print("[Test] GET /health")
    try:
        resp = requests.get(f"{base_url}/health", timeout=5)
    except requests.exceptions.ConnectionError:
        print(f"  [FAIL] Cannot connect to {base_url}. Is the service running?")
        return False

    print(f"  Status : {resp.status_code}")
    print(f"  Body   : {resp.json()}")
    ok = resp.status_code == 200
    print(f"  Result : {'PASS' if ok else 'FAIL'}")
    return ok


def test_infer(
    base_url: str,
    image_path: str,
    project: str,
    device: str,
    task: str,
    device_name: str = "",
    extra_fields: dict = None,
):
    """测试 POST /v1/iqc/infer：正常推理请求。"""
    print("\n" + "=" * 60)
    print("[Test] POST /v1/iqc/infer  (正常请求)")
    print(f"  Image   : {image_path}")
    print(f"  project : {project}")
    print(f"  device  : {device}")
    print(f"  task    : {task}")

    if not os.path.exists(image_path):
        print(f"  [SKIP] Image not found: {image_path}")
        return None

    # 新格式：数组形式
    task_payload = [
        {"project": project},
        {"device": device},
        {"task": task},
        {"device_name": device_name},
    ]
    if extra_fields:
        task_payload.append(extra_fields)

    with open(image_path, "rb") as f:
        files = {"image": (os.path.basename(image_path), f, "image/jpeg")}
        data = {"task": json.dumps(task_payload, ensure_ascii=False)}
        try:
            resp = requests.post(
                f"{base_url}/v1/iqc/infer",
                files=files,
                data=data,
                timeout=60,
            )
        except requests.exceptions.ConnectionError:
            print(f"  [FAIL] Cannot connect to {base_url}.")
            return None

    print(f"  Status : {resp.status_code}")
    result = resp.json()
    print("  Response:")
    print(json.dumps(result, ensure_ascii=False, indent=4))

    if result.get("success"):
        fields = result.get("fields", [])
        print(f"\n  [OK] {len(fields)} field(s) recognized:")
        for f in fields:
            print(
                f"    Field {f['field_id']}: '{f['recognized_text']}'  "
                f"confidence={f['confidence']}  iou={f['iou_with_template']}"
            )
    else:
        print(f"\n  [Pipeline] {result.get('error', 'No error message')}")

    return result


def test_bad_task(base_url: str, image_path: str):
    """验证缺失必填字段时返回 400。"""
    print("\n" + "=" * 60)
    print("[Test] POST /v1/iqc/infer  (缺少 device → 期望 400)")

    if not os.path.exists(image_path):
        print(f"  [SKIP] Image not found: {image_path}")
        return

    bad_task = [{"project": "iqc"}, {"task": "1"}]  # 故意缺少 device
    with open(image_path, "rb") as f:
        files = {"image": (os.path.basename(image_path), f, "image/jpeg")}
        data = {"task": json.dumps(bad_task)}
        resp = requests.post(
            f"{base_url}/v1/iqc/infer",
            files=files,
            data=data,
            timeout=10,
        )

    print(f"  Status : {resp.status_code}")
    print(f"  Body   : {resp.json()}")
    ok = resp.status_code == 400
    print(f"  Result : {'PASS' if ok else 'FAIL'} (expected 400, got {resp.status_code})")


def test_missing_template(base_url: str, image_path: str):
    """验证模板文件不存在时返回 404。"""
    print("\n" + "=" * 60)
    print("[Test] POST /v1/iqc/infer  (模板不存在 → 期望 404)")

    if not os.path.exists(image_path):
        print(f"  [SKIP] Image not found: {image_path}")
        return

    task = [
        {"project": "iqc"},
        {"device": "NONEXISTENT_DEVICE"},
        {"task": "99999"},
    ]
    with open(image_path, "rb") as f:
        files = {"image": (os.path.basename(image_path), f, "image/jpeg")}
        data = {"task": json.dumps(task, ensure_ascii=False)}
        resp = requests.post(
            f"{base_url}/v1/iqc/infer",
            files=files,
            data=data,
            timeout=10,
        )

    print(f"  Status : {resp.status_code}")
    print(f"  Body   : {resp.json()}")
    ok = resp.status_code == 404
    print(f"  Result : {'PASS' if ok else 'FAIL'} (expected 404, got {resp.status_code})")


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="IQC Pipeline 服务测试脚本",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--url", default=DEFAULT_SERVICE_URL, help="服务地址")
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="测试图像路径")
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="项目名，如 iqc／点检")
    parser.add_argument("--device", dest="device", default=DEFAULT_DEVICE, help="设备标识：设备名称#型号#厂商（后两项可缺省）")
    parser.add_argument("--tool", dest="device", help=argparse.SUPPRESS)
    parser.add_argument("--task", default=DEFAULT_TASK, help="任务序号，如 1 或 task_1")
    parser.add_argument("--device-name", default=DEFAULT_DEVICE_NAME, help="设备名称")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    base_url = args.url.rstrip("/")

    print(f"Target service: {base_url}")

    # ── 测试 1: 健康检查 ──
    alive = test_health(base_url)
    if not alive:
        sys.exit(1)

    # ── 测试 2: 正常推理 ──
    test_infer(
        base_url=base_url,
        image_path=args.image,
        project=args.project,
        device=args.device,
        task=args.task,
        device_name=args.device_name,
        extra_fields={"operator": "test_script"},
    )

    # # ── 测试 3: 缺失必填字段 ──
    # test_bad_task(base_url, args.image)

    # # ── 测试 4: 模板不存在 ──
    # test_missing_template(base_url, args.image)

    # print("\n" + "=" * 60)
    # print("All tests done.")
