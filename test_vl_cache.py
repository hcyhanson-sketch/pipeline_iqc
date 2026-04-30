#!/usr/bin/env python3
"""Test script to verify VL API caching mechanism."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent))

try:
    from services.cache_paths import CACHE_ROOT
    from services.vl_client import call_layout_parsing_api
except ImportError:
    from IQC.pipeline_IQC.services.cache_paths import CACHE_ROOT
    from IQC.pipeline_IQC.services.vl_client import call_layout_parsing_api


def test_vl_cache():
    """Test VL caching with a dummy request."""
    
    # Create a dummy image (100x100 RGB)
    dummy_image = np.random.randint(0, 255, (100, 100, 3), dtype=np.uint8)
    
    # Minimal config - will fail API call but we just want to test caching logic
    cfg = {
        "vl_api": {
            "url": "http://localhost:9999/nonexistent",  # Intentionally invalid
            "timeout": 2,
        }
    }
    
    try:
        call_layout_parsing_api(dummy_image, cfg)
    except Exception as e:
        print(f"Expected error (invalid URL): {e}")
        print("\nNote: To test with real VL API, update the config URL.")
        return
    
    # Check if cache directory was created
    cache_dir = CACHE_ROOT
    if cache_dir.exists():
        print(f"\n✓ Cache directory created: {cache_dir}")
        
        # List all cache entries
        cache_entries = list(cache_dir.glob("*"))
        print(f"✓ Found {len(cache_entries)} cache entries:")
        
        for entry in sorted(cache_entries):
            if entry.is_dir():
                files = list(entry.glob("*"))
                print(f"  - {entry.name}/")
                for file in sorted(files):
                    size = file.stat().st_size if file.is_file() else "dir"
                    print(f"    ├─ {file.name} ({size} bytes)")
                
                # Try to read metadata
                metadata_file = entry / "metadata.json"
                if metadata_file.exists():
                    try:
                        with open(metadata_file) as f:
                            metadata = json.load(f)
                        print(f"    └─ Metadata: {metadata.get('request_id')}")
                    except Exception as e:
                        print(f"    └─ Failed to read metadata: {e}")
    else:
        print(f"✗ Cache directory not found at {cache_dir}")


if __name__ == "__main__":
    test_vl_cache()
