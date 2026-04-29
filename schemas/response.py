"""Response builders — produce plain dicts (framework-agnostic).

The API layer wraps them in ``JSONResponse`` / ``HTTPException`` as needed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.context import PipelineContext


def build_success_response(ctx: "PipelineContext", task_data: dict) -> dict:
    """Build the standard success JSON response from a completed context."""
    results = ctx.postprocess_results or ctx.recognition_results or []

    fields = [
        {
            "field_id": r["field_id"],
            "recognized_text": r["recognized_text"],
            "confidence": round(float(r["confidence"]), 4),
            "iou_with_template": round(float(r["iou_with_template"]), 4),
            "structured_value": r.get("structured_value"),
            "postprocess_input": r.get("postprocess_input", {}),
        }
        for r in results
    ]

    pp_meta = dict(ctx.postprocess_meta or {})
    pp_meta["project"] = task_data.get("project", "")
    pp_meta["task"] = task_data

    return {
        "success": True,
        "task": task_data,
        "fields": fields,
        "screens_detected": len(ctx.screens or []),
        "matched_count": len(ctx.matched or []),
        "unmatched_count": len(ctx.unmatched or []),
        "postprocess": pp_meta,
    }


def build_no_screen_response(task_data: dict, reason: str = "") -> dict:
    """Build a ``success=False`` response when no screen was detected."""
    return {
        "success": False,
        "task": task_data,
        "error": reason or "No screen detected in the uploaded image",
        "fields": [],
    }


def build_error_response(task_data: dict, error_msg: str) -> dict:
    """Build a generic error response dict."""
    return {
        "success": False,
        "task": task_data,
        "error": error_msg,
        "fields": [],
    }
