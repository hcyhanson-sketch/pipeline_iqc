"""Stage: post-process recognition results with pluggable handlers.

Add new handlers to ``POSTPROCESS_HANDLERS`` and reference them by name
in the routing config's ``postprocess_handler`` field.

Example config snippet::

    {"match": {"project": "iqc", "tool": "ZN00001232"},
     "postprocess_handler": "strip_unit", ...}
"""

from __future__ import annotations

import re as _re

try:
    from pipeline_IQC.stages.base import register
except ImportError:
    from stages.base import register


# ─────────────────────────────────────────────
# Handler implementations
# ─────────────────────────────────────────────

def _pp_default(ctx) -> tuple:
    """Default handler: pass-through with matched-item aggregation per field_id."""
    pp_cfg = ctx.cfg.get("postprocess", {})
    enabled = bool(pp_cfg.get("enabled", False))
    regex_rules = pp_cfg.get("regex_rules", []) if isinstance(pp_cfg, dict) else []

    matched_by_field: dict = {}
    for m in ctx.matched or []:
        fid = m.get("frame_id")
        if fid is not None:
            matched_by_field.setdefault(fid, []).append(m)

    processed = []
    for r in ctx.recognition_results or []:
        fid = r.get("field_id")
        linked = matched_by_field.get(fid, [])
        processed.append({
            **r,
            "postprocess_input": {
                "field_id": fid,
                "matched_count": len(linked),
                "matched_items": linked,
            },
        })

    meta = {
        "enabled": enabled,
        "regex_rules_count": len(regex_rules) if isinstance(regex_rules, list) else 0,
        "applied_rules": 0,
        "note": "postprocess placeholder; text unchanged",
        "context_summary": {
            "screens_count": len(ctx.screens or []),
            "text_detections_count": len(ctx.text_detections or []),
            "matched_count": len(ctx.matched or []),
            "unmatched_count": len(ctx.unmatched or []),
            "template_path": ctx.template_path,
        },
    }
    return processed, meta


def _pp_strip_unit(ctx) -> tuple:
    """Strip trailing unit strings (e.g. ``'12.3mA'`` → ``'12.3'``).

    Falls back to default aggregation for the metadata.
    """
    processed, meta = _pp_default(ctx)
    unit_pattern = _re.compile(r"([\d.]+)\s*[a-zA-Zμ°%Ω]+$")
    applied = 0
    for item in processed:
        text = item.get("recognized_text", "")
        m = unit_pattern.match(text)
        if m:
            item["recognized_text"] = m.group(1)
            applied += 1
    meta["applied_rules"] = applied
    meta["note"] = f"strip_unit: {applied} field(s) cleaned"
    return processed, meta


# ─────────────────────────────────────────────
# Handler registry (extend here for new handlers)
# ─────────────────────────────────────────────

POSTPROCESS_HANDLERS: dict[str, callable] = {
    "default": _pp_default,
    "strip_unit": _pp_strip_unit,
}


# ─────────────────────────────────────────────
# Stage entry point
# ─────────────────────────────────────────────

@register("postprocess")
def stage_postprocess(ctx):
    """Dispatch to the configured postprocess handler."""
    handler_name = ctx.cfg.get("postprocess_handler", "default")
    handler = POSTPROCESS_HANDLERS.get(handler_name)
    if handler is None:
        raise RuntimeError(
            f"Unknown postprocess handler: {handler_name!r}. "
            f"Available: {sorted(POSTPROCESS_HANDLERS.keys())}"
        )
    ctx.postprocess_results, ctx.postprocess_meta = handler(ctx)
