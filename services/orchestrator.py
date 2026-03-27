"""Linear pipeline orchestrator.

Executes named stages in order, passing the shared PipelineContext.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.context import PipelineContext


def run_stages(
    ctx: "PipelineContext",
    stage_names: list[str] | None = None,
) -> "PipelineContext":
    """Execute pipeline stages linearly.

    Args:
        ctx:         shared context (all stages read/write to it)
        stage_names: explicit list; defaults to ``ctx.cfg["_stages"]``

    Returns:
        The same *ctx* with intermediate fields populated by each stage.

    May raise:
        ``stages.base.PipelineEarlyStop`` — pipeline stopped normally
        (e.g. no screen detected).
    """
    # Importing the stages package triggers auto-registration of all
    # built-in stages via stages/__init__.py → @register decorators.
    try:
        import pipeline_IQC.stages                      # noqa: F401
        from pipeline_IQC.stages.base import STAGE_REGISTRY
    except ImportError:
        import stages                                    # noqa: F401
        from stages.base import STAGE_REGISTRY

    if stage_names is None:
        stage_names = ctx.cfg.get("_stages", [])

    for name in stage_names:
        if name not in STAGE_REGISTRY:
            raise RuntimeError(
                f"Unknown stage: {name!r}. "
                f"Registered: {sorted(STAGE_REGISTRY.keys())}"
            )
        STAGE_REGISTRY[name](ctx)

    return ctx
