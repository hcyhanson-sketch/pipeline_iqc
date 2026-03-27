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

    ctx.best_screen = max(ctx.screens, key=lambda s: s.get("confidence", 0))
    ctx.deskewed, _M, _pts = extract_and_deskew_screen(
        ctx.image, ctx.best_screen["points"],
    )
    ctx.debug.save_image("01b_deskew_screen", "deskewed_screen.jpg", ctx.deskewed)
