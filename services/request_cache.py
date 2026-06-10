"""Request-level caching for external API calls.

Saves every input image received from external requests to cache folder
with fine granularity (timestamp + UUID per request).
"""

from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import cv2

from .cache_paths import get_cache_root

_LOG = logging.getLogger(__name__)


def cleanup_old_request_cache(retention_days: int = 7) -> int:
    """Remove request cache subdirectories older than ``retention_days``.

    Args:
        retention_days: Keep days window. ``<=0`` means no cleanup.

    Returns:
        Number of deleted request directories.
    """
    if retention_days <= 0:
        return 0

    cache_dir = get_cache_root()
    cutoff_ts = datetime.now().timestamp() - retention_days * 24 * 3600
    deleted = 0

    try:
        for child in cache_dir.iterdir():
            if not child.is_dir():
                continue
            # request cache folder format: YYYYMMDD_HHMMSS_xxxxxxxx
            # fallback to mtime only for robustness.
            try:
                is_old = child.stat().st_mtime < cutoff_ts
            except OSError:
                continue

            if not is_old:
                continue

            try:
                shutil.rmtree(child)
                deleted += 1
            except Exception as e:
                _LOG.warning(f"Failed to remove old cache dir {child}: {e}")
    except Exception as e:
        _LOG.warning(f"Failed to scan cache root for cleanup: {e}")

    if deleted:
        _LOG.info(
            "Request cache cleanup done: retention_days=%s, deleted=%s",
            retention_days,
            deleted,
        )
    return deleted


def cache_input_image(image_bgr, task_data: dict, request=None) -> Path | None:
    """Cache input image from external request with requester info.
    
    Creates directory structure:
        /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/
        <YYYYMMDD_HHMMSS_<UUID>>/
            image.jpg           - input image
            task.json           - task metadata (project/device/task)
            request_info.json   - requester details (IP, User-Agent, etc.)
    
    Args:
        image_bgr: Input image (BGR format from cv2.imdecode)
        task_data: Parsed task dict with keys: project, device, task
        request: FastAPI Request object (optional, for extracting requester info)
    """
    try:
        cache_dir = get_cache_root()
        
        # Create subdirectory with timestamp and UUID for fine granularity
        now = datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        uuid_str = str(uuid4())[:8]
        request_dir = cache_dir / f"{timestamp}_{uuid_str}"
        request_dir.mkdir(exist_ok=True, parents=True)
        
        # 1. Save input image
        ok, encoded = cv2.imencode(".jpg", image_bgr)
        if ok:
            image_path = request_dir / "image.jpg"
            with open(image_path, "wb") as f:
                f.write(encoded.tobytes())
        
        # 2. Save task metadata
        task_cache = {
            "timestamp": now.isoformat(),
            "request_id": f"{timestamp}_{uuid_str}",
            "project": task_data.get("project"),
            "device": task_data.get("device"),
            "task": task_data.get("task"),
            "image_shape": list(image_bgr.shape) if hasattr(image_bgr, "shape") else None,
        }
        task_path = request_dir / "task.json"
        with open(task_path, "w", encoding="utf-8") as f:
            json.dump(task_cache, f, indent=2, ensure_ascii=False)
        
        # 3. Save request info (requester details)
        request_info = _extract_request_info(request, now)
        request_info_path = request_dir / "request_info.json"
        with open(request_info_path, "w", encoding="utf-8") as f:
            json.dump(request_info, f, indent=2, ensure_ascii=False)
        
        _LOG.info(f"Input request cached to {request_dir}")
        return request_dir
        
    except Exception as e:
        _LOG.warning(f"Failed to cache input request: {e}")
        return None


def cache_response_content(request_dir: Path | None, response_content: dict, status_code: int = 200) -> None:
    """Cache API response content into request cache directory.

    Args:
        request_dir: Request cache directory returned by ``cache_input_image``.
        response_content: Response JSON body sent to client.
        status_code: HTTP response status code.
    """
    if request_dir is None:
        return

    try:
        payload = {
            "timestamp": datetime.now().isoformat(),
            "status_code": status_code,
            "response": response_content,
        }
        response_path = request_dir / "response.json"
        with open(response_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    except Exception as e:
        _LOG.warning(f"Failed to cache response content: {e}")


def _extract_request_info(request, timestamp: datetime) -> dict:
    """Extract requester information from FastAPI Request object.
    
    Args:
        request: FastAPI Request object or None
        timestamp: Request timestamp
        
    Returns:
        Dictionary with requester details
    """
    info = {
        "timestamp": timestamp.isoformat(),
        "ip_address": None,
        "port": None,
        "user_agent": None,
        "accept_language": None,
        "content_type": None,
        "headers": {},
    }
    
    if request is None:
        info["note"] = "Request object not available"
        return info
    
    # Extract IP and port
    if hasattr(request, "client") and request.client:
        info["ip_address"] = request.client.host
        info["port"] = request.client.port
    
    # Extract useful headers
    if hasattr(request, "headers"):
        headers_dict = dict(request.headers)
        
        # Common headers for audit trail
        audit_headers = [
            "user-agent",
            "accept-language", 
            "accept-encoding",
            "content-type",
            "content-length",
            "host",
            "referer",
            "authorization",  # username if present
            "x-forwarded-for",  # client IP if behind proxy
            "x-real-ip",  # real IP if behind proxy
            "x-client-id",  # custom client identifier
            "x-user-id",  # custom user identifier
            "x-request-id",  # request tracking
        ]
        
        for header in audit_headers:
            if header in headers_dict:
                key = header.replace("-", "_")
                info[key] = headers_dict[header]
        
        # Store all headers for reference (but exclude sensitive ones)
        sensitive_headers = {"authorization", "cookie", "x-api-key"}
        for k, v in headers_dict.items():
            if k.lower() not in sensitive_headers:
                info["headers"][k.lower()] = v
    
    return info
