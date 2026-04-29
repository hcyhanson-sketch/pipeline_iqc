"""VL API client helpers.

This module calls external VL service and extracts HTML table snippets
from response JSON. All external requests are cached with fine granularity.
"""

from __future__ import annotations

import base64
import json
import logging
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import cv2
import requests

_LOG = logging.getLogger(__name__)


def _find_values_by_key(node: Any, target_key: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == target_key:
                found.append(v)
            found.extend(_find_values_by_key(v, target_key))
    elif isinstance(node, list):
        for item in node:
            found.extend(_find_values_by_key(item, target_key))
    return found


def _collect_html_tables_from_text(text: str) -> list[str]:
    """Collect complete <table>...</table> snippets from text."""
    if not isinstance(text, str):
        return []

    low = text.lower()
    tables: list[str] = []
    start = 0
    while True:
        i = low.find("<table", start)
        if i < 0:
            break
        j = low.find("</table>", i)
        if j < 0:
            break
        j_end = j + len("</table>")
        tables.append(text[i:j_end])
        start = j_end
    return tables


def call_layout_parsing_api(image_bgr, cfg: dict) -> dict:
    """Call external VL layout parsing API and return response JSON.
    
    Automatically caches all request details (image, payload, response) to:
      cache/<YYYYMMDD_HHMMSS_<UUID>>/
    """
    vl_cfg = cfg.get("vl_api", {}) if isinstance(cfg, dict) else {}
    url = str(vl_cfg.get("url", "")).strip()
    if not url:
        raise RuntimeError("VL API url is required: cfg['vl_api']['url']")

    timeout = int(vl_cfg.get("timeout", 600))

    ok, encoded = cv2.imencode(".jpg", image_bgr)
    if not ok:
        raise RuntimeError("Failed to encode input image for VL API")

    file_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")

    payload = {
        "logId": vl_cfg.get("logId", "pipeline_iqc_vl"),
        "file": file_b64,
        "fileType": vl_cfg.get("fileType", 1),
        "visualize": vl_cfg.get("visualize", True),
        "useLayoutDetection": vl_cfg.get("useLayoutDetection", True),
        "prettifyMarkdown": vl_cfg.get("prettifyMarkdown", True),
        "layoutThreshold": vl_cfg.get("layoutThreshold", 0.2),
        "useChartRecognition": vl_cfg.get("useChartRecognition", True),
    }

    payload_extra = vl_cfg.get("payload", {})
    if isinstance(payload_extra, dict):
        payload.update(deepcopy(payload_extra))

    headers = {"Content-Type": "application/json"}
    extra_headers = vl_cfg.get("headers", {})
    if isinstance(extra_headers, dict):
        for k, v in extra_headers.items():
            headers[str(k)] = str(v)

    # Make API call
    resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
    resp.raise_for_status()

    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError("Invalid VL API response: root is not JSON object")

    if data.get("errorCode") != 0:
        raise RuntimeError(f"VL API error {data.get('errorCode')}: {data.get('errorMsg')}")

    # Cache the request and response with fine granularity
    _cache_vl_request(image_bgr, payload, data)

    return data


def extract_html_tables_from_vl_response(data: dict) -> list[str]:
    """Extract HTML table snippets from VL response JSON."""
    if not isinstance(data, dict):
        return []

    texts: list[str] = []

    # Preferred path: result.layoutParsingResults[*].markdown.text
    result = data.get("result", {})
    if isinstance(result, dict):
        pages = result.get("layoutParsingResults", [])
        if isinstance(pages, list):
            for page in pages:
                if not isinstance(page, dict):
                    continue
                md = page.get("markdown", {})
                if isinstance(md, dict):
                    txt = md.get("text")
                    if isinstance(txt, str) and txt.strip():
                        texts.append(txt)

    # Fallback: recursive lookup for any key named 'text'
    for v in _find_values_by_key(data, "text"):
        if isinstance(v, str) and v.strip():
            texts.append(v)

    tables: list[str] = []
    for txt in texts:
        tables.extend(_collect_html_tables_from_text(txt))

    # de-duplicate while keeping order
    uniq: list[str] = []
    seen = set()
    for t in tables:
        key = t.strip()
        if key and key not in seen:
            seen.add(key)
            uniq.append(key)
    return uniq


def _create_cache_dir() -> Path:
    """Create cache directory in current working directory.
    
    Returns:
        Path to cache directory (created if needed)
    """
    cache_dir = Path.cwd() / "cache"
    cache_dir.mkdir(exist_ok=True, parents=True)
    return cache_dir


def _cache_vl_request(image_bgr, payload: dict, response: dict) -> None:
    """Cache VL API request and response with fine granularity.
    
    Creates directory structure:
        cache/<YYYYMMDD_HHMMSS_<UUID>>/
            input.jpg          - input image
            request.json       - request payload (with file key stripped for size)
            response.json      - response body
            metadata.json      - metadata about the request/response
    """
    try:
        cache_dir = _create_cache_dir()
        
        # Create subdirectory with timestamp and UUID for fine granularity
        now = datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        uuid_str = str(uuid4())[:8]
        request_dir = cache_dir / f"{timestamp}_{uuid_str}"
        request_dir.mkdir(exist_ok=True, parents=True)
        
        # 1. Save input image
        ok, encoded = cv2.imencode(".jpg", image_bgr)
        if ok:
            image_path = request_dir / "input.jpg"
            with open(image_path, "wb") as f:
                f.write(encoded.tobytes())
        
        # 2. Save request payload (strip large file field)
        request_cache = deepcopy(payload)
        if "file" in request_cache:
            file_b64 = request_cache["file"]
            request_cache["file"] = f"<base64 image, {len(file_b64)} chars>"
        
        request_path = request_dir / "request.json"
        with open(request_path, "w", encoding="utf-8") as f:
            json.dump(request_cache, f, indent=2, ensure_ascii=False)
        
        # 3. Save response body
        response_path = request_dir / "response.json"
        with open(response_path, "w", encoding="utf-8") as f:
            json.dump(response, f, indent=2, ensure_ascii=False)
        
        # 4. Save metadata
        metadata = {
            "timestamp": now.isoformat(),
            "request_id": f"{timestamp}_{uuid_str}",
            "image_shape": list(image_bgr.shape) if hasattr(image_bgr, "shape") else None,
            "request_keys": list(request_cache.keys()),
            "response_errorCode": response.get("errorCode"),
            "cache_path": str(request_dir),
        }
        metadata_path = request_dir / "metadata.json"
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False)
        
        _LOG.info(f"VL API request cached to {request_dir}")
        
    except Exception as e:
        _LOG.warning(f"Failed to cache VL request: {e}")
