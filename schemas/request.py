"""Task parsing and template resolution — framework-agnostic.

Functions raise ``ValueError`` / ``FileNotFoundError``; the API layer
converts them to appropriate HTTP errors.
"""

from __future__ import annotations

import json
import os
import re


def parse_task(task_json_str: str) -> dict:
    """Parse and validate task JSON string.

    Supports array format::

        [{"project":"iqc"}, {"tool":"ZN00001232"}, {"task":"task_1"}]

    and flat object format::

        {"project":"iqc", "tool":"ZN00001232", "task":"1"}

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

    required = ["project", "tool", "task"]
    missing = [f for f in required if not task.get(f)]
    if missing:
        raise ValueError(f"Missing required task fields: {missing}")

    return task


def resolve_template_path(task: dict, templates_root: str) -> str:
    """Resolve template file path from task fields.

    Convention: ``<templates_root>/devices/<tool>/task_<x>.png``

    ``task`` field accepts ``'1'`` or ``'task_1'``.

    Raises ``ValueError`` for bad format, ``FileNotFoundError`` if file missing.
    """
    if not templates_root:
        raise ValueError(
            f"templates_root not configured for project {task.get('project')!r}"
        )

    tool = task["tool"]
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

    template_path = os.path.join(templates_root, "devices", tool, f"{task_name}.png")
    if not os.path.exists(template_path):
        raise FileNotFoundError(
            f"Template not found for project={task.get('project')!r}, "
            f"tool={tool!r}, task={task_val!r} (resolved as {task_name!r}). "
            f"Expected path: {template_path}"
        )
    return template_path
