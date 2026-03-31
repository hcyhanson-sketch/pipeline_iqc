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
      "condition": {"project": "iqc"},
      "profile": "default"
    }
  ],
  "pipelines": {
    "default": ["detect_screen", "deskew", "detect_text", "match_rois", "recognize_text", "postprocess"]
  },
  "projects": {
    "iqc": {
      "templates_root": "templates/devices"
    }
  }
}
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
  - `tool`：设备标识，格式为 `设备名称#型号#厂商`（后两项可缺省）
  - `task`：任务序号（如 `1`）

**示例：**

```bash
curl -X POST "http://127.0.0.1:8001/v1/iqc/infer" \
  -F 'image=@data/test_images/Image_1.jpg' \
  -F 'task={"project":"iqc","tool":"万用表#287C#Fluke","task":"1"}'
```

**成功响应：**

```json
{
  "success": true,
  "task": {
    "project": "iqc",
    "tool": "万用表#287C#Fluke",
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
python test_api.py

# 指定参数
python test_api.py --url http://127.0.0.1:8001 \
                   --project iqc \
                   --tool "万用表#287C#Fluke" \
                   --task 1 \
                   --image data/test_images/Image_4.jpg
```

### test_network_connectivity.py（纯标准库）

用于测试网络通路，无需额外依赖，可在独立环境中执行。

```bash
# 运行默认测试
python test_network_connectivity.py

# 指定参数
python test_network_connectivity.py --url http://172.16.92.211:8001 \
                                     --project iqc \
                                     --tool "万用表#287C#Fluke" \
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
3. 支持向后兼容的旧格式：`devices/<tool>/task_<id>.png`

---

## 批处理脚本

### pipeline_full.py

支持本地批量处理或直接指定模板路径：

```bash
# 使用配置文件和默认项目/工具/任务
python pipeline_full.py --config service_config.json \
                        --input data/test_images/Image_1.jpg

# 直接指定模板路径（旧模式）
python pipeline_full.py --config service_config.json \
                        --input data/test_images/Image_1.jpg \
                        --template templates/devices/IQC/万用表#287C#Fluke/task_1.png
```

---

## 项目结构

```
pipeline_IQC/
├── README.md                         # 本文件
├── service_config.json               # 服务配置（必需）
├── pipeline_service_app.py           # 微服务入口
├── pipeline_full.py                  # 批处理脚本
├── test_api.py                       # API 测试脚本
├── test_network_connectivity.py      # 网络通路测试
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

## 常见问题

### Q: 如何新增一个设备？

A: 在 `templates/devices/<项目>/<设备名#型号#厂商>/` 目录下放入 `task_1.png` 等模板即可。

### Q: 如何修改识别精度？

A: 调整 `service_config.json` 中的模型参数，或修改 `stages/` 中对应算子的阈值。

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
