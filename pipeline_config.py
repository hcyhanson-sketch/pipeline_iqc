"""Configuration loader for the pipeline.

Loads defaults from a JSON file and merges command-line overrides.
"""

import json
import os


def load_config(config_path: str = None) -> dict:
    """Load configuration dictionary from JSON file.

    If path is None or not exists, returns empty dict.
    """
    if config_path and os.path.exists(config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            try:
                cfg = json.load(f)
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
