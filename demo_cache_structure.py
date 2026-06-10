#!/usr/bin/env python3
"""
缓存流程演示和验证脚本

显示请求级缓存和 VL API 缓存的层级关系
"""

import json
from pathlib import Path

def demo_cache_structure():
    """演示缓存目录结构"""
    
    print("=" * 70)
    print("IQC Pipeline 请求缓存机制")
    print("=" * 70)
    
    print("""
【设计原理】
   任何外部请求都在 /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache 目录保存
    
    1. 请求层缓存（services/request_cache.py）
       └─ 何时触发：每个 /v1/iqc/infer 请求
       └─ 保存内容：输入图像 + 任务元数据
       
    2. VL API 缓存（services/vl_client.py） - 仅 VL 路径
       └─ 何时触发：调用外部 VL 模型 API
       └─ 保存内容：API 请求 + 响应数据
       
【执行流程】
    /v1/iqc/infer 请求进来
         │
         ├─→ 解析任务参数 (parse_task)
         │
         ├─→ 路由决策 (resolve_profile)
         │
         ├─→ 解码图像 (cv2.imdecode)
         │
         ├─→ 缓存输入 ⭐ (cache_input_image)
         │   └─→ /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/
         │       ├─ image.jpg
         │       └─ task.json
         │
         ├─→ 执行流水线 (run_stages)
         │   │
         │   └─→ (可能) 调用 VL API
         │       └─→ 缓存 VL 交互 ⭐ (_cache_vl_api_interaction)
         │           └─→ /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/vl_api/
         │               ├─ payload.json
         │               ├─ response.json
         │               └─ metadata.json
         │
         └─→ 返回响应

【缓存目录结构】

/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/
│
├── 20260429_140000_a1b2c3d4/   # 第 1 个请求（OCR 路径）
│   ├── image.jpg               # 输入图像
│   └── task.json               # 任务信息: {project, device, task, ...}
│
├── 20260429_140001_e5f6g7h8/   # 第 2 个请求（VL 路径）
│   ├── image.jpg               # 输入图像
│   ├── task.json               # 任务信息
│   └── vl_api/                 # VL API 子目录
│       ├── payload.json        # VL 请求载荷
│       ├── response.json       # VL 响应数据
│       └── metadata.json       # VL 请求元数据
│
└── 20260429_140002_i9j0k1l2/   # 第 3 个请求
    ├── image.jpg
    └── task.json

【文件详解】

① image.jpg
   - JPEG 编码的输入图像
   - 所有外部请求都有

② task.json
   - 请求的任务元信息
   - 内容：{timestamp, request_id, project, device, task, image_shape}

③ vl_api/payload.json (仅 VL 请求)
   - VL API 请求载荷
   - file 字段被缩略以节省空间

④ vl_api/response.json (仅 VL 请求)
   - VL API 完整响应
   - 包括 errorCode, errorMsg, result 等

⑤ vl_api/metadata.json (仅 VL 请求)
   - VL 请求元数据
   - 内容：{timestamp, request_id, image_shape, response_errorCode}

【关键特性】

✓ 自动触发：无需配置，自动保存所有外部请求
✓ 细粒度：请求隔离，时间戳+UUID，高并发安全
✓ 容错：缓存失败不影响主流程，仅记录警告
✓ 审计：完整记录外部交互用于调试和性能分析
✓ 分离：请求层和 API 层缓存分离，职责清晰

【代码位置】

- 请求层缓存：services/request_cache.py::cache_input_image()
- VL API 缓存：services/vl_client.py::_cache_vl_api_interaction()
- 路由集成：pipeline_service_app.py::infer() [第 4.5 步]
- 文档说明：CACHE_MECHANISM.md

【测试】

查看缓存：
   ls -la /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/
  
查看特定请求：
   cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_140001_e5f6g7h8/task.json
   cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_140001_e5f6g7h8/vl_api/payload.json

清理缓存：
   rm -rf /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/  # 删除整个缓存目录
    """)
    
    print("\n" + "=" * 70)
    print("更多信息请查看：CACHE_MECHANISM.md")
    print("=" * 70)


if __name__ == "__main__":
    demo_cache_structure()
