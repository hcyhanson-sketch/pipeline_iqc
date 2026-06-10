"""Route (project, device, task) → runtime profile.

Matching rules
--------------
1. Scan ``config["routing"]`` top→bottom.
2. Each rule's ``"match"`` dict: every key present must equal the request
   value; absent keys are wildcards.
3. First full match wins.
4. If no rule matches → ``ValueError`` (caller decides HTTP status).

Profile merge
-------------
1. ``model_profiles[rule.model_profile]``  (single-level ``_base`` inheritance)
2. ``projects[project]`` non-model fields (``templates_root``, …)
3. Rule-level ``params`` overrides
4. Pipeline name + postprocess_handler
"""

from __future__ import annotations

from copy import deepcopy


# ──────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────

def _resolve_model_profile(name: str, profiles: dict) -> dict:
    """Resolve a model_profile by name with **single-level** ``_base``."""
    if name not in profiles:
        raise ValueError(
            f"Unknown model_profile: {name!r}. "
            f"Available: {list(profiles.keys())}"
        )
    profile = deepcopy(profiles[name])
    base_name = profile.pop("_base", None)
    if base_name:
        if base_name not in profiles:
            raise ValueError(
                f"model_profile {name!r} references _base={base_name!r} "
                f"which does not exist"
            )
        base = deepcopy(profiles[base_name])
        # single-level only — reject chained _base
        if "_base" in base:
            raise ValueError(
                f"model_profile {base_name!r} also has _base — "
                f"only single-level inheritance is supported"
            )
        base.update(profile)  # child overrides base
        profile = base
    return profile


def _match_rule(rule_match: dict, task: dict) -> bool:
    """True if every key in *rule_match* equals the corresponding *task* value."""
    def _device_equivalent(a, b) -> bool:
        def _split_device(raw: str) -> tuple[str, str, str]:
            s = str(raw or "").strip()
            if not s:
                return "", "", ""
            parts = [p.strip() for p in s.split("#")]
            if len(parts) == 1:
                return parts[0], "", ""
            if len(parts) == 2:
                return parts[0], parts[1], ""
            return parts[0], parts[1], "#".join(parts[2:]).strip()

        def _norm(s: str) -> str:
            return str(s or "").strip().casefold()

        a_name, a_model, a_vendor = _split_device(str(a))
        b_name, b_model, b_vendor = _split_device(str(b))

        # name must match
        if _norm(a_name) != _norm(b_name):
            return False

        # if both sides omit model+vendor, treat as same
        a_no_mv = (not _norm(a_model)) and (not _norm(a_vendor))
        b_no_mv = (not _norm(b_model)) and (not _norm(b_vendor))
        if a_no_mv and b_no_mv:
            return True

        # otherwise require full exact device text match (backward-compatible)
        return str(a).strip() == str(b).strip()

    for key, expected in rule_match.items():
        actual = task.get(key)
        if key == "device":
            if not _device_equivalent(actual, expected):
                return False
        else:
            if actual != expected:
                return False
    return True


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

def get_all_resolved_profiles(config: dict) -> dict:
    """Resolve all ``model_profiles`` (with ``_base``).

    Returns ``{name: resolved_dict}`` — used at startup for preloading.
    """
    model_profiles = config.get("model_profiles", {})
    return {
        name: _resolve_model_profile(name, model_profiles)
        for name in model_profiles
        if not name.startswith("_")
    }


def resolve_profile(task: dict, config: dict) -> dict:
    """Resolve a full runtime profile for the given *task*.

    Returns
    -------
    dict
        Merged config with model fields, ``_stages`` list,
        ``postprocess_handler``, thresholds, etc.

    Raises
    ------
    ValueError
        If no routing rule matches or referenced names are missing.
    """
    routing = config.get("routing", [])
    model_profiles = config.get("model_profiles", {})
    projects = config.get("projects", {})
    pipelines_defs = config.get("pipelines", {})

    project_name = task.get("project", "")

    # ── 1. Match routing rule (top→bottom, first match wins) ──
    matched_rule = None
    for rule in routing:
        if _match_rule(rule.get("match", {}), task):
            matched_rule = rule
            break

    if matched_rule is None:
        raise ValueError(
            f"No routing rule matched for task {task!r}. "
            f"Check 'routing' in service config."
        )

    # ── 2. Resolve model profile ──
    mp_name = matched_rule.get("model_profile", "default")
    profile = _resolve_model_profile(mp_name, model_profiles)

    # ── 3. Merge project-level non-model fields ──
    proj_cfg = projects.get(project_name, {})
    for key in ("templates_root", "iou_threshold", "crop_margin"):
        if key in proj_cfg and key not in profile:
            profile[key] = proj_cfg[key]

    # ── 4. Rule-level param overrides ──
    profile.update(matched_rule.get("params", {}))

    # ── 5. Pipeline stages ──
    pipeline_name = matched_rule.get("pipeline", "standard")
    if pipeline_name not in pipelines_defs:
        raise ValueError(
            f"Pipeline {pipeline_name!r} not found. "
            f"Available: {list(pipelines_defs.keys())}"
        )
    profile["_pipeline_name"] = pipeline_name
    profile["_stages"] = list(pipelines_defs[pipeline_name])

    # ── 6. Postprocess handler name ──
    profile["postprocess_handler"] = matched_rule.get(
        "postprocess_handler", "default"
    )

    return profile


def resolve_profile_from_flat_cfg(cfg: dict) -> dict:
    """Wrap a legacy flat config (batch mode) into the profile structure.

    Allows ``pipeline_full.py`` / ``pipeline_core.py`` to work without a
    routing table by injecting the default stage list and handler.
    """
    profile = deepcopy(cfg)
    profile.setdefault("_pipeline_name", "standard")
    profile.setdefault("_stages", [
        "detect_screen", "deskew", "detect_text",
        "match_rois", "recognize_text", "postprocess",
    ])
    profile.setdefault("postprocess_handler", "default")
    return profile
