"""Task parsing and template resolution — framework-agnostic.

Functions raise ``ValueError`` / ``FileNotFoundError``; the API layer
converts them to appropriate HTTP errors.
"""

from __future__ import annotations

import json
import os
import re


def _norm(s: str) -> str:
    return str(s or "").strip().casefold()


def _split_tool(tool_text: str) -> tuple[str, str, str]:
    """Split device text as ``name#model#vendor`` (model/vendor optional)."""
    raw = str(tool_text or "").strip()
    if not raw:
        return "", "", ""
    parts = [p.strip() for p in raw.split("#")]
    if len(parts) == 1:
        return parts[0], "", ""
    if len(parts) == 2:
        return parts[0], parts[1], ""
    # More than 3 segments: merge extras into vendor part.
    return parts[0], parts[1], "#".join(parts[2:]).strip()


def _canonicalize_tool(tool_text: str) -> str:
    """Canonicalize device text when model/vendor are omitted.

    Examples:
      透过率##  -> 透过率
      透过率    -> 透过率
      透过率#A#M -> keep as-is
    """
    raw = str(tool_text or "").strip()
    if not raw:
        return raw
    name, model, vendor = _split_tool(raw)
    if "#" in raw and not _norm(model) and not _norm(vendor):
        return name
    return raw


def _resolve_project_dir(devices_root: str, project: str) -> str | None:
    """Resolve project directory under ``<templates_root>/devices``.

    Supports exact and case-insensitive matching (e.g. ``iqc`` -> ``IQC``).
    Returns absolute path or ``None`` if not found.
    """
    project_raw = str(project or "").strip()
    if not project_raw:
        return None

    direct = os.path.join(devices_root, project_raw)
    if os.path.isdir(direct):
        return direct

    p_norm = _norm(project_raw)
    try:
        for name in os.listdir(devices_root):
            full = os.path.join(devices_root, name)
            if os.path.isdir(full) and _norm(name) == p_norm:
                return full
    except FileNotFoundError:
        return None
    return None


def _find_similar_tools(candidates: list[str], req_tool: str, limit: int = 3) -> list[str]:
    """Find up to `limit` devices with similar prefix to req_tool.

    Returns list of similar device names, sorted by relevance.
    """
    req_name, _, _ = _split_tool(req_tool)
    req_name_n = _norm(req_name)

    # Group candidates by normalized name prefix
    prefixes = {}
    for cand in candidates:
        c_name, _, _ = _split_tool(cand)
        c_name_n = _norm(c_name)
        # Count common prefix chars
        common = 0
        for rc, cc in zip(req_name_n, c_name_n):
            if rc == cc:
                common += 1
            else:
                break
        if common > 0:
            prefixes.setdefault(common, []).append(cand)

    if not prefixes:
        return candidates[:limit]

    # Return top matches by common prefix length
    result = []
    for length in sorted(prefixes.keys(), reverse=True):
        result.extend(sorted(prefixes[length]))
        if len(result) >= limit:
            break
    return result[:limit]


def _pick_device_dir(candidates_root: str, req_tool: str) -> str:
    """Pick a device directory by new rule.

    Rule:
    - Compare by device *name* first (before '#').
    - Only when multiple same-name dirs exist, use model/vendor to disambiguate.

    On mismatch, include similar tools in error message for quick correction.
    """
    req_name, req_model, req_vendor = _split_tool(req_tool)
    req_name_n = _norm(req_name)
    req_model_n = _norm(req_model)
    req_vendor_n = _norm(req_vendor)

    if not req_name_n:
        raise ValueError("Invalid device value: empty device name")

    try:
        dir_names = [
            d for d in os.listdir(candidates_root)
            if os.path.isdir(os.path.join(candidates_root, d))
        ]
    except FileNotFoundError:
        dir_names = []

    # 1) Name match
    same_name: list[str] = []
    for d in dir_names:
        d_name, _, _ = _split_tool(d)
        if _norm(d_name) == req_name_n:
            same_name.append(d)

    if not same_name:
        # Suggest similar tools
        similar = _find_similar_tools(dir_names, req_tool, limit=3)
        hint = ""
        if similar:
            hint = f"\n  Did you mean one of: {similar}"
        raise FileNotFoundError(
            f"No device template directory matched name={req_name!r} under {candidates_root}{hint}"
        )

    # If unique by name, ignore model/vendor as requested.
    if len(same_name) == 1:
        return os.path.join(candidates_root, same_name[0])

    # 2) Multiple same-name candidates: use model/vendor to disambiguate.
    model_filtered = same_name
    if req_model_n:
        model_filtered = []
        for d in same_name:
            _, d_model, _ = _split_tool(d)
            if _norm(d_model) == req_model_n:
                model_filtered.append(d)
        if not model_filtered:
            raise FileNotFoundError(
                f"Found multiple device dirs with name={req_name!r}, "
                f"but none matched model={req_model!r}. Candidates: {same_name}"
            )

    if len(model_filtered) == 1:
        return os.path.join(candidates_root, model_filtered[0])

    vendor_filtered = model_filtered
    if req_vendor_n:
        vendor_filtered = []
        for d in model_filtered:
            _, _, d_vendor = _split_tool(d)
            if _norm(d_vendor) == req_vendor_n:
                vendor_filtered.append(d)
        if not vendor_filtered:
            raise FileNotFoundError(
                f"Found multiple device dirs with name/model match, "
                f"but none matched vendor={req_vendor!r}. Candidates: {model_filtered}"
            )

    if len(vendor_filtered) == 1:
        return os.path.join(candidates_root, vendor_filtered[0])

    raise FileNotFoundError(
        "Ambiguous device template directory. "
        f"device={req_tool!r}, candidates={vendor_filtered}. "
        "Please provide full form: 设备名称#型号#厂商"
    )


def parse_task(task_json_str: str) -> dict:
    """Parse and validate task JSON string.

    Supports array format::

        [{"project":"iqc"}, {"device":"ZN00001232"}, {"task":"task_1"}]

    and flat object format::

        {"project":"iqc", "device":"ZN00001232", "task":"1"}

    Raises ``ValueError`` on invalid input.
    """
    try:
        raw = json.loads(task_json_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid task JSON: {e}")

    if isinstance(raw, list):
        task: dict = {}
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("task array elements must be JSON objects")
            task.update(item)
    elif isinstance(raw, dict):
        task = raw
    else:
        raise ValueError(
            "task must be a JSON object or an array of JSON objects"
        )

    if task.get("device") is None and task.get("tool") is not None:
        task["device"] = task.get("tool")

    required = ["project", "device", "task"]
    missing = [f for f in required if not task.get(f)]
    if missing:
        raise ValueError(f"Missing required task fields: {missing}")

    # Compatibility: 透过率## should be treated the same as 透过率.
    task["device"] = _canonicalize_tool(task.get("device", ""))
    task.pop("tool", None)

    return task


def resolve_template_path(task: dict, templates_root: str) -> str:
    """Resolve template file path from task fields.

    New convention:
    ``<templates_root>/devices/<project>/<device_dir>/task_<x>.png``

    ``device`` value supports ``设备名#型号#厂商`` (model/vendor optional).
    If multiple device directories share the same device name, model/vendor
    are used for disambiguation.

    Backward compatibility:
    if project-level directory is missing, fallback to old path
    ``<templates_root>/devices/<device>/task_<x>.png``.

    ``task`` field accepts ``'1'`` or ``'task_1'``.

    Raises ``ValueError`` for bad format, ``FileNotFoundError`` if file missing.
    """
    if not templates_root:
        raise ValueError(
            f"templates_root not configured for project {task.get('project')!r}"
        )

    project = str(task.get("project", "")).strip()
    device = str(task["device"]).strip()
    task_val = str(task["task"]).strip()

    if re.fullmatch(r"task_\d+", task_val):
        task_name = task_val
    elif re.fullmatch(r"\d+", task_val):
        task_name = f"task_{task_val}"
    else:
        raise ValueError(
            "Invalid task format. "
            "Expected digits like '1' or prefixed form like 'task_1'."
        )

    devices_root = os.path.join(templates_root, "devices")

    exts = (".png", ".jpg", ".jpeg")

    # Prefer new structure: devices/<project>/<device_dir>/task_x.(png|jpg|jpeg)
    project_dir = _resolve_project_dir(devices_root, project)
    if project_dir:
        picked_device_dir = _pick_device_dir(project_dir, device)
        for ext in exts:
            template_path = os.path.join(picked_device_dir, f"{task_name}{ext}")
            if os.path.exists(template_path):
                return template_path

        raise FileNotFoundError(
            f"Template not found for project={project!r}, device={device!r}, "
            f"task={task_val!r} (resolved as {task_name!r}). "
            f"Expected one of: {[os.path.join(picked_device_dir, f'{task_name}{e}') for e in exts]}"
        )

    # Fallback old structure: devices/<device>/task_x.(png|jpg|jpeg)
    for ext in exts:
        legacy_path = os.path.join(devices_root, device, f"{task_name}{ext}")
        if os.path.exists(legacy_path):
            return legacy_path

    raise FileNotFoundError(
        f"Template not found for project={project!r}, device={device!r}, "
        f"task={task_val!r} (resolved as {task_name!r}). "
        f"Tried new layout under project dir and legacy paths under devices/{device}/"
    )
