"""Stage: recognize_vl.

Send image to external VL API and store extracted HTML table snippets
for postprocess handlers.
"""

from __future__ import annotations

try:
    from pipeline_IQC.stages.base import register
    from pipeline_IQC.services.vl_client import (
        call_layout_parsing_api,
        extract_html_tables_from_vl_response,
    )
except ImportError:
    from stages.base import register
    from services.vl_client import (
        call_layout_parsing_api,
        extract_html_tables_from_vl_response,
    )


@register("recognize_vl")
def stage_recognize_vl(ctx):
    """Call VL API and store html table snippets in recognition_results."""
    data = call_layout_parsing_api(ctx.image, ctx.cfg)
    html_tables = extract_html_tables_from_vl_response(data)

    # keep data in the same structure consumed by postprocess/response builders
    ctx.recognition_results = [
        {
            "field_id": 0,
            "recognized_text": "vl_table_extract",
            "confidence": 1.0,
            "iou_with_template": 1.0,
            "vl_html_tables": html_tables,
        }
    ]
