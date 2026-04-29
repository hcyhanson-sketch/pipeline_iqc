"""Built-in pipeline stages — importing this package auto-registers them all."""

from . import (          # noqa: F401 — side-effect imports trigger @register
    detect_screen,
    deskew,
    detect_text,
    match_rois,
    recognize_text,
    recognize_vl,
    postprocess,
)
