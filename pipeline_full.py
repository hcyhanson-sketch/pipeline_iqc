
# pipeline_full.py - 完整的 Pipeline 脚本

"""
Wrapper script for the pipeline.  Loads configuration, parses command
line arguments, and delegates processing to the Pipeline class.
"""

import argparse
import sys
import os

# ensure package modules accessible when running as script
_pkg_root = os.path.dirname(os.path.abspath(__file__))
if _pkg_root not in sys.path:
    sys.path.insert(0, _pkg_root)

from utils.pipeline_config import load_config, merge_args
from utils.pipeline_core import Pipeline


def main():
    parser = argparse.ArgumentParser(
        description='Pipeline: Screen Detection -> Text Detection -> ROI Matching -> Text Recognition',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''Examples:
  python pipeline_full.py --config config.json
'''
    )

    parser.add_argument('--config', '-c', help='Path to JSON configuration file')
    # lightweight overrides
    parser.add_argument('--input', '-i', help='Input image path')
    parser.add_argument('--template', '-t', help='Template image path')
    parser.add_argument('--screen-detect-model', '-m', help='YOLO screen detection model path')
    parser.add_argument('--debug-dir', '-d', help='Debug output directory')
    parser.add_argument('--det-model', help='Text detection model name')
    parser.add_argument('--rec-model', help='Text recognition model name')
    parser.add_argument('--rec-model-dir', help='Text recognition model directory')
    parser.add_argument('--device', help='Device for inference')
    parser.add_argument('--iou-threshold', type=float, help='Minimum IOU to consider ROI matched')
    parser.add_argument('--crop-margin', type=int, help='Margin pixels to expand recognition crops')

    args = parser.parse_args()
    cfg_file = args.config
    cfg = load_config(cfg_file)
    args_dict = {k: v for k, v in vars(args).items() if k != 'config'}
    merged = merge_args(cfg, args_dict)
    if cfg_file and os.path.exists(cfg_file):
        merged["_config_file_path"] = os.path.abspath(cfg_file)

    pipeline = Pipeline(merged)
    try:
        pipeline.run()
    except Exception as e:
        print(f"Pipeline failed: {e}")
        raise


if __name__ == '__main__':
    main()
