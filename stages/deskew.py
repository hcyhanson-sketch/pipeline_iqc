"""Stage: select best screen and apply perspective deskew."""

from __future__ import annotations

try:
    from pipeline_IQC.stages.base import register, PipelineEarlyStop
    from pipeline_IQC.utils.pipeline_utils import extract_and_deskew_screen
except ImportError:
    from stages.base import register, PipelineEarlyStop
    from utils.pipeline_utils import extract_and_deskew_screen


@register("deskew")
def stage_deskew(ctx):
    """Select best screen → perspective transform → ``ctx.deskewed``.

    Raises ``PipelineEarlyStop`` when no screens were detected.
    """
    if not ctx.screens:
        raise PipelineEarlyStop("No screen detected in the uploaded image",
                                step="deskew")

    strategy = str(ctx.cfg.get("screen_select_strategy", "max_confidence")).strip()
    if strategy in {"left_top", "relative_left_top"}:
        def _screen_key_left_top(screen: dict):
            pts = screen.get("points") or []
            if not pts:
                # invalid boxes go to the end
                return (float("inf"), float("inf"), 1.0)
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            cx = sum(xs) / len(xs)
            cy = sum(ys) / len(ys)
            # top-most first, then left-most, then higher confidence as tie-break
            return (cy, cx, -float(screen.get("confidence", 0.0)))

        if strategy == "left_top":
            ctx.best_screen = min(ctx.screens, key=_screen_key_left_top)
        else:
            # relative-left-top: compare each candidate against all candidates
            candidates = []
            for idx, s in enumerate(ctx.screens):
                pts = s.get("points") or []
                if not pts:
                    continue
                xs = [float(p[0]) for p in pts]
                ys = [float(p[1]) for p in pts]
                candidates.append({
                    "idx": idx,
                    "cx": sum(xs) / len(xs),
                    "cy": sum(ys) / len(ys),
                    "confidence": float(s.get("confidence", 0.0)),
                })

            if not candidates:
                ctx.best_screen = max(ctx.screens, key=lambda s: s.get("confidence", 0))
            elif len(candidates) == 1:
                ctx.best_screen = ctx.screens[candidates[0]["idx"]]
            else:
                by_x = sorted(candidates, key=lambda c: c["cx"])
                by_y = sorted(candidates, key=lambda c: c["cy"])
                rank_x = {c["idx"]: i for i, c in enumerate(by_x)}
                rank_y = {c["idx"]: i for i, c in enumerate(by_y)}

                denom = float(len(candidates) - 1)
                scored = []
                for c in candidates:
                    rx = rank_x[c["idx"]] / denom
                    ry = rank_y[c["idx"]] / denom
                    conf = min(1.0, max(0.0, c["confidence"]))
                    score = 0.5 * rx + 0.5 * ry - 0.1 * conf
                    scored.append({**c, "rank_x": rx, "rank_y": ry, "score": score})

                scored.sort(key=lambda c: (c["score"], -c["confidence"]))
                chosen = scored[0]
                ctx.best_screen = ctx.screens[chosen["idx"]]
                ctx.debug.save_json(
                    "01b_deskew_screen",
                    "screen_selection.json",
                    {
                        "strategy": "relative_left_top",
                        "candidates": scored,
                        "selected_idx": chosen["idx"],
                    },
                )
    else:
        ctx.best_screen = max(ctx.screens, key=lambda s: s.get("confidence", 0))

    ctx.deskewed, _M, _pts = extract_and_deskew_screen(
        ctx.image, ctx.best_screen["points"],
    )
    ctx.debug.save_image("01b_deskew_screen", "deskewed_screen.jpg", ctx.deskewed)
