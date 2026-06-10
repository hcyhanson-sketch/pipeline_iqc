# IQC Pipeline 服务

> 一个高效的设备检测与文本识别微服务，专为工业质检场景设计。

## 功能概述

- ✅ 屏幕检测（YOLO 目标检测）
- ✅ 文本检测与识别（PaddleOCR）
- ✅ 模板匹配与 ROI 识别
- ✅ 灵活的多设备管理与路由
- ✅ 快速启动的 FastAPI 微服务
- ✅ 完整的网络连通性测试工具

---

## 快速开始

### 1. 环境要求

- Python 3.8+
- pip 包管理

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置服务

编辑 `service_config.json`（或复制 `service_config.json.example`）：

```json
{
  "model_profiles": {
    "default": {
      "det_model": "ch_PP-OCRv4_det",
      "rec_model": "ch_PP-OCRv4_rec",
      "screen_detect_model": "models/yolo_screen.pt",
      "device": "cpu",
      "templates_root": "templates"
    }
  },
  "routing": [
    {
      "match": {"project": "iqc"},
      "model_profile": "default",
      "pipeline": "standard",
      "postprocess_handler": "default"
    }
  ],
  "pipelines": {
    "standard": ["detect_screen", "deskew", "detect_text", "match_rois", "recognize_text", "postprocess"]
  },
  "projects": {
    "iqc": {
      "templates_root": "templates/devices"
    }
  }
}
```

### 3.1 批测试配置（JSONC 注释开关）

批测试配置文件推荐使用 `config_example.jsonc`，支持：

- `//` 行注释
- `/* ... */` 块注释
- 尾逗号

可直接通过注释实现“开关式”选择数据集。

GPU 可在配置中指定：

```jsonc
{
  "device": "gpu:0"
}
```

也可命令行覆盖：

```bash
python pipeline_full.py -c config_example.jsonc --device gpu:1
```

### 4. 启动服务

```bash
python pipeline_service_app.py --config service_config.json --port 8001
```

输出示例：
```
[Service] Starting server at http://0.0.0.0:8001
[Service] API docs: http://localhost:8001/docs
```

### 5. 健康检查

```bash
curl http://127.0.0.1:8001/health
```

响应：
```json
{"status":"ok","mode":"service","version":"2.0.0"}
```

---

## API 接口

### 推理接口

**请求：** `POST /v1/iqc/infer`

**字段：**
- `image`：图片文件（jpg/png）
- `task`：JSON 字符串，包含以下字段
  - `project`：项目名称（如 `iqc`）
  - `device`：设备标识，格式为 `设备名称#型号#厂商`（后两项可缺省）
  - `task`：任务序号（如 `1`）

**示例：**

```bash
curl -X POST "http://127.0.0.1:8001/v1/iqc/infer" \
  -F 'image=@data/test_images/Image_1.jpg' \
  -F 'task={"project":"iqc","device":"万用表#287C#Fluke","task":"1"}'
```

**成功响应：**

```json
{
  "success": true,
  "task": {
    "project": "iqc",
    "device": "万用表#287C#Fluke",
    "task": "1"
  },
  "fields": [
    {
      "field_id": 0,
      "recognized_text": "007.62",
      "confidence": 0.9649,
      "iou_with_template": 0.132
    }
  ],
  "screens_detected": 1,
  "matched_count": 1,
  "unmatched_count": 0
}
```

**VL 表格模式响应**（走 VL pipeline 时，`fields[].structured_value` 包含完整表格结构）：

```json
{
  "fields": [
    {
      "field_id": 0,
      "recognized_text": "tables=2",
      "confidence": 1.0,
      "iou_with_template": null,
      "structured_value": {
        "mode": "vl_tables",
        "tables": [
          {
            "table_index": 0,
            "row_count": 3,
            "column_count_max": 4,
            "rows": [
              {"row_index": 0, "cells": ["序号", "项目", "标准值", "实测值"]},
              {"row_index": 1, "cells": ["1", "透过率", "≥90%", "92.5%"]}
            ]
          }
        ]
      }
    }
  ]
}
```

**常见错误码：**
- `400`：参数错误（缺字段、图片非法等）
- `404`：模板不存在
- `500`：服务内部错误

---

## 测试工具

### test_api.py（基于 requests）

用于快速验证服务接口。

```bash
# 运行默认测试
python tools/test_api.py

# 指定参数
python tools/test_api.py --url http://127.0.0.1:8001 \
                         --project iqc \
                         --device "万用表#287C#Fluke" \
                         --task 1 \
                         --image data/test_images/Image_4.jpg
```

### test_network_connectivity.py（纯标准库）

用于测试网络通路，无需额外依赖，可在独立环境中执行。

```bash
# 运行默认测试
python tools/test_network_connectivity.py

# 指定参数
python tools/test_network_connectivity.py --url http://172.16.92.211:8001 \
                                          --project iqc \
                                          --device "万用表#287C#Fluke" \
                                          --task 1
```

---

## 模板目录结构

模板按项目和设备组织，支持大小写兼容：

```
templates/
└── devices/
    └── IQC/                              # 项目目录（大小写兼容）
        ├── 万用表#287C#Fluke/
        │   ├── task_1.png                # 第 1 个任务的模板
        │   └── task_2.png
        ├── 兆欧表#BFN-TR1800#BFN/
        │   └── task_1.png
        └── 光照度测试仪/
            └── task_1.png
```

**匹配规则：**
1. 按设备名称匹配（不区分大小写）
2. 若存在同名设备的多个版本，再按型号/厂商精确匹配
3. 支持向后兼容的旧格式：`devices/<device>/task_<id>.png`

---

## 批处理脚本

### pipeline_full.py

支持本地批量处理或直接指定模板路径：

```bash
# 使用配置文件和默认项目/工具/任务
python pipeline_full.py --config config_example.jsonc \
                        --input data/test_images/Image_1.jpg

# 直接指定模板路径（旧模式）
python pipeline_full.py --config config_example.jsonc \
                        --input data/test_images/Image_1.jpg \
                        --template templates/devices/IQC/万用表#287C#Fluke/task_1.png
```

---

## 项目结构

```
pipeline_IQC/
├── README.md                         # 本文件
├── config_example.jsonc              # 批测试配置（支持注释）
├── service_config.json               # 服务配置（必需）
├── pipeline_service_app.py           # 微服务入口
├── pipeline_full.py                  # 批处理脚本
├── tools/
│   ├── test_api.py                   # API 测试脚本
│   ├── test_network_connectivity.py  # 网络通路测试
│   ├── test_orientation.py           # 方向相关测试
│   ├── test_rec.py                   # 识别测试
│   └── test_text_detect.py           # 文本检测测试
├── utils/
│   ├── pipeline_config.py            # 配置加载
│   ├── pipeline_core.py              # 核心处理逻辑
│   └── pipeline_utils.py             # 工具函数
├── services/
│   ├── context.py                    # 执行上下文
│   ├── resolver.py                   # 路由解析
│   ├── orchestrator.py               # 流程编排
│   └── model_registry.py             # 模型缓存
├── stages/
│   ├── base.py                       # 算子基类
│   ├── detect_screen.py              # 屏幕检测
│   ├── deskew.py                     # 图像纠偏
│   ├── detect_text.py                # 文本检测
│   ├── match_rois.py                 # ROI 匹配
│   ├── recognize_text.py             # 文本识别
│   └── postprocess.py                # 后处理
├── schemas/
│   ├── request.py                    # 请求解析
│   └── response.py                   # 响应组装
├── templates/                        # 设备模板目录
└── data/
    └── test_images/                  # 测试图像
```

---

## 架构设计

服务采用分层架构，便于扩展和维护：

### Layer 1: API 路由层
- **文件**：`pipeline_service_app.py`
- **职责**：HTTP 参数解析、响应组装
- **API**：`GET /health`、`POST /v1/iqc/infer`

### Layer 2: 解析与路由
- **文件**：`services/resolver.py`、`schemas/request.py`
- **职责**：解析任务 JSON → 匹配配置规则 → 定位模板
- **特性**：灵活的多项目/多设备管理、大小写兼容

### Layer 3: 流程编排
- **文件**：`services/orchestrator.py`
- **职责**：按 pipeline 配置线性执行各算子
- **扩展**：在 `stages/` 目录添加新算子即可

### Layer 4: 算子实现
- **文件**：`stages/*.py`
- **职责**：具体的处理逻辑（检测、识别、匹配等）
- **可插拔**：任意组合与替换

### 跨层数据流
- **上下文**：`services/context.py` 的 `PipelineContext`
- **模型缓存**：`services/model_registry.py`（全局去重）

---

## 路由与流程编排（详细示例）

本项目将“用哪个模型”和“跑哪些阶段”拆开配置：

- `routing`：根据 `task` 选择 `model_profile` + `pipeline`
- `pipelines`：定义阶段顺序（stage list）
- `model_profiles`：定义模型与运行参数

### 1) 路由规则如何匹配

匹配逻辑（`services/resolver.py`）：

1. 从上到下扫描 `routing`
2. 使用规则中的 `match` 做精确匹配
3. `match` 里没写的字段视为通配
4. **第一条命中即停止**（first match wins）

示例：

```json
{
  "routing": [
    {
      "match": {"project": "iqc", "device": "万用表#287C#Fluke", "task": "1"},
      "model_profile": "hiq_acc",
      "pipeline": "standard",
      "postprocess_handler": "meter_v1"
    },
    {
      "match": {"project": "iqc", "device": "万用表#287C#Fluke"},
      "model_profile": "hiq_fast",
      "pipeline": "fast",
      "postprocess_handler": "meter_v1"
    },
    {
      "match": {"project": "iqc"},
      "model_profile": "default",
      "pipeline": "standard",
      "postprocess_handler": "default"
    }
  ]
}
```

当请求为：

```json
{"project":"iqc","device":"万用表#287C#Fluke","task":"1"}
```

会命中第一条规则（不会继续匹配后面的规则）。

### 2) 流程编排如何执行

`services/orchestrator.py` 按 `pipeline` 对应的 stage 列表顺序执行。

示例：

```json
{
  "pipelines": {
    "standard": [
      "detect_screen",
      "deskew",
      "detect_text",
      "match_rois",
      "recognize_text",
      "postprocess"
    ],
    "fast": [
      "detect_screen",
      "detect_text",
      "match_rois",
      "recognize_text"
    ]
  }
}
```

- `standard`：精度优先（含纠偏和后处理）
- `fast`：速度优先（跳过部分阶段）

### 3) model_profile 与 project 参数如何合并

最终执行配置来源（由 `resolve_profile()` 合并）：

1. `model_profiles[model_profile]`
2. `projects[project]` 中的非模型字段（如 `templates_root`）
3. `routing[i].params`（最高优先级覆盖）
4. `pipeline` 解析为 `_stages`

示例：

```json
{
  "model_profiles": {
    "default": {
      "det_model": "PP-OCRv5_server_det",
      "rec_model": "PP-OCRv5_mobile_rec",
      "device": "gpu:0"
    },
    "hiq_fast": {
      "_base": "default",
      "device": "gpu:1"
    }
  },
  "projects": {
    "iqc": {
      "templates_root": "/data/templates"
    }
  },
  "routing": [
    {
      "match": {"project": "iqc", "device": "万用表#287C#Fluke"},
      "model_profile": "hiq_fast",
      "pipeline": "fast",
      "params": {"iou_threshold": 0.1}
    }
  ]
}
```

### 4) 推荐配置顺序（避免误命中）

- 先写“最具体”规则（project+device+task）
- 再写“中等粒度”规则（project+device）
- 最后写“兜底”规则（project）

示例顺序：

1. `{"match":{"project":"iqc","device":"A","task":"1"}}`
2. `{"match":{"project":"iqc","device":"A"}}`
3. `{"match":{"project":"iqc"}}`

### 5) 常见错误与排查

- 报错 `No routing rule matched...`
  - 检查 `routing[*].match` 是否与请求字段完全一致
  - 注意 `task` 值是字符串（如 `"1"`）

- 报错 `Pipeline 'xxx' not found`
  - 检查 `routing[*].pipeline` 是否存在于 `pipelines`

- 跑了错误的规则
  - 多数是规则顺序问题：把更具体的规则提前

---

## 常见问题

### Q: 如何新增一个设备？

A: 在 `templates/devices/<项目>/<设备名#型号#厂商>/` 目录下放入 `task_1.png` 等模板即可。

### Q: 如何修改识别精度？

A: 调整 `service_config.json` 中的模型参数，或修改 `stages/` 中对应算子的阈值。

### Q: 批测试可以在配置里指定 GPU 吗？

A: 可以。在 `config_example.jsonc` 中设置：
```jsonc
"device": "gpu:0"
```
也可以通过命令行临时覆盖：
```bash
python pipeline_full.py -c config_example.jsonc --device gpu:1
```

### Q: 服务启动提示"端口被占用"？

A: 服务会自动清理旧进程，若失败请手动检查：
```bash
lsof -i :8001  # 查看占用进程
kill -9 <PID>  # 强杀（若需要）
```

### Q: 如何支持新的设备或任务？

A: 
1. 创建模板目录：`templates/devices/IQC/<设备名#型号#厂商>/`
2. 上传模板图像：`task_1.png`、`task_2.png` 等
3. 更新 `service_config.json` 的 routing 规则（如需特殊配置）
4. 重启服务

---

## 性能指标

- **模型预热时间**：约 5-10 秒（首次启动）
- **单张图像推理时间**：约 200-500ms（含屏幕检测 + 文本识别）
- **并发能力**：FastAPI + Uvicorn 支持多进程扩展

---

## 许可证

内部项目，未另行声明。

---

## 联系方式

如有问题或建议，请联系开发团队。
