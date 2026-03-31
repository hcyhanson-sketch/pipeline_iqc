"""Configuration loader for the pipeline.

Loads defaults from a JSON file and merges command-line overrides.
"""

import json
import os


def _strip_jsonc_comments(text: str) -> str:
    """Remove // and /* */ comments from JSON-like text.

    Keeps comment markers inside string literals untouched.
    """
    out = []
    i = 0
    n = len(text)
    in_string = False
    escaped = False

    while i < n:
        ch = text[i]

        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue

        # line comment: // ...\n
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue

        # block comment: /* ... */
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _remove_trailing_commas(text: str) -> str:
    """Remove trailing commas before ] or } outside string literals."""
    out = []
    i = 0
    n = len(text)
    in_string = False
    escaped = False

    while i < n:
        ch = text[i]

        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue

        if ch == ",":
            j = i + 1
            while j < n and text[j] in {" ", "\t", "\r", "\n"}:
                j += 1
            if j < n and text[j] in {"]", "}"}:
                i += 1
                continue

        out.append(ch)
        i += 1

    return "".join(out)


def _loads_json_or_jsonc(raw_text: str) -> dict:
    """Parse JSON text with optional JSONC comments and trailing commas."""
    cleaned = _strip_jsonc_comments(raw_text)
    cleaned = _remove_trailing_commas(cleaned)
    return json.loads(cleaned)


def load_config(config_path: str = None) -> dict:
    """Load configuration dictionary from JSON file.

    If path is None or not exists, returns empty dict.
    """
    if config_path and os.path.exists(config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            try:
                cfg = _loads_json_or_jsonc(f.read())
            except json.JSONDecodeError as e:
                raise RuntimeError(f"Failed to parse config file {config_path}: {e}")
        return cfg
    return {}


def merge_args(cfg: dict, args: dict) -> dict:
    """Overlay arguments (namespace->dict) onto config.

    CLI args override config values.
    """
    merged = cfg.copy()
    for k, v in args.items():
        if v is not None:
            merged[k] = v
    return merged
