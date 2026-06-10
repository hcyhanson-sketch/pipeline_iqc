# IQC 服务 API 使用指南

> 面向外部调用方的简明接口文档

## 服务地址

- **本地**：`http://127.0.0.1:8001`
- **局域网**：`http://<服务器IP>:8001`

## API 接口

### 1. 健康检查

**用途**：验证服务是否正常运行

**请求**
```
GET /health
```

**cURL 示例**
```bash
curl http://127.0.0.1:8001/health
```

**成功响应**（HTTP 200）
```json
{"status":"ok","mode":"service","version":"2.0.0"}
```

---

### 2. 推理接口

**用途**：上传设备截图，返回文本识别结果

**请求**
```
POST /v1/iqc/infer
Content-Type: multipart/form-data
```

**表单字段**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `image` | 文件 | ✅ | 待识别图像（jpg/png） |
| `task` | JSON 字符串 | ✅ | 任务描述 |

**task JSON 格式**

对象格式（推荐）：
```json
{
  "project": "iqc",
  "device": "万用表#287C#Fluke",
  "task": "1"
}
```

数组格式（兼容）：
```json
[
  {"project": "iqc"},
  {"device": "万用表#287C#Fluke"},
  {"task": "1"}
]
```

**字段说明**

| 字段 | 必填 | 说明 | 示例 |
|------|------|------|------|
| `project` | ✅ | 项目名称 | `iqc`、`点检` |
| `device` | ✅ | 设备标识，格式 `设备名#型号#厂商` | `万用表#287C#Fluke`<br>`兆欧表#BFN-TR1800`<br>`光照度测试仪` |
| `task` | ✅ | 任务序号 | `1`、`2` 等 |

**device 字段说明**

- **格式**：`设备名称#型号#厂商`
- **后两项**：可缺省（仅设备名时无需 `#`）
- **匹配规则**：
  1. 先按设备名称匹配（不区分大小写）
  2. 若存在多个同名设备版本，再用型号/厂商精确匹配

**有效示例**
- `万用表#287C#Fluke` ✅ 全量
- `万用表#287C` ✅ 缺厂商
- `万用表` ✅ 仅设备名

**cURL 示例**
```bash
curl -X POST "http://127.0.0.1:8001/v1/iqc/infer" \
  -F 'image=@image.jpg' \
  -F 'task={"project":"iqc","device":"万用表#287C#Fluke","task":"1"}'
```

**Python requests 示例**
```python
import requests
import json

url = "http://172.16.92.211:8001/v1/iqc/infer"
files = {"image": open("万用表_2.jpg", "rb")}
data = {
    "task": json.dumps({
        "project": "iqc",
        "device": "万用表#287C#Fluke",
        "task": "1"
    }, ensure_ascii=False)
}

response = requests.post(url, files=files, data=data)
print(response.json())
```

---

## 响应格式

### 成功响应（HTTP 200）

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

**VL 表格模式响应示例**（`device` 走 VL pipeline，如 `透过率##`）

```json
{
  "success": true,
  "task": {
    "project": "IQC手持设备读数识别",
    "device": "透过率##",
    "task": "1"
  },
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
              {"row_index": 1, "cells": ["1", "透过率", "≥90%", "92.5%"]},
              {"row_index": 2, "cells": ["2", "雾度", "≤1%", "0.8%"]}
            ]
          }
        ]
      }
    }
  ],
  "screens_detected": 1,
  "matched_count": 0,
  "unmatched_count": 0
}
```

**字段说明**

| 字段 | 说明 |
|------|------|
| `success` | 识别是否成功 |
| `task` | 回显输入的任务信息 |
| `fields` | 识别到的字段数组 |
| `fields[].field_id` | 字段编号（从 0 开始） |
| `fields[].recognized_text` | 识别摘要文本；VL 表格模式下为 `"tables=N"` |
| `fields[].confidence` | 识别置信度（0-1） |
| `fields[].iou_with_template` | 与模板的 IoU 匹配度（0-1），VL 模式下为 `null` |
| `fields[].structured_value` | 结构化输出，仅 VL pipeline 返回，见下表 |
| `structured_value.mode` | 固定为 `"vl_tables"` |
| `structured_value.tables` | 解析出的表格数组（支持多表） |
| `structured_value.tables[].table_index` | 表格序号（从 0 开始） |
| `structured_value.tables[].row_count` | 行数 |
| `structured_value.tables[].column_count_max` | 最大列数 |
| `structured_value.tables[].rows` | 行数据数组 |
| `structured_value.tables[].rows[].row_index` | 行序号（从 0 开始） |
| `structured_value.tables[].rows[].cells` | 该行各单元格文本列表 |
| `structured_value.parse_errors` | 解析失败的表格信息（可选，正常时不存在） |
| `screens_detected` | 检测到的屏幕数 |
| `matched_count` | 成功匹配的字段数 |
| `unmatched_count` | 未匹配的字段数 |

### 错误响应

**HTTP 400 - 请求参数错误**
```json
{"detail": "Missing required field: 'device'"}
```

常见原因：
- 缺少必填字段（project/device/task）
- JSON 格式非法
- 图片无法解码

**HTTP 404 - 模板不存在**
```json
{"detail": "Template not found: templates/devices/IQC/测试设备/task_1.png"}
```

解决方案：
- 确认 device 名称拼写无误
- 确认模板文件已上传到服务器

**HTTP 500 - 服务内部错误**
```json
{"detail": "RuntimeError: ..."}
```

原因：模型加载失败、GPU 内存不足等，请查看服务日志。

---

## 速查表

### 常用 device 示例

| 设备名 | device 值 | 备注 |
|--------|--------|------|
| 万用表 | `万用表#287C#Fluke` | 含型号和厂商 |
| | `万用表#287C` | 省略厂商 |
| | `万用表` | 仅设备名 |
| 兆欧表 | `兆欧表#BFN-TR1800#BFN` | 含厂商 BFN |
| 光照度测试仪 | `光照度测试仪` | 无型号/厂商 |

### 常用 project 值

- `iqc` - 首检工序
- `点检` - 日常检查

### 常用 task 值

- `1` - 第一个任务
- `2` - 第二个任务
- 以此类推

---

## 常见问题

**Q: 返回 404，但我确定模板已上传？**

A: 检查目录大小写。服务支持大小写兼容，但请确认 project 目录名与实际一致（如请求 `iqc` 时，目录应为 `IQC` 或 `iqc`）。

**Q: 识别率低？**

A: 检查以下几点：
- 模板图像是否清晰
- 字段区域是否在模板中标出
- 设备截图质量与模板匹配度

**Q: 如何处理多语言（汉/英）？**

A: 当前使用 PaddleOCR，已支持汉英混合识别，无需特殊配置。

**Q: 能否批量处理多个任务？**

A: 目前仅支持单张图像一次一个任务。多任务请多次调用接口。

---

## 性能参考

| 指标 | 数值 |
|------|------|
| 单张图像推理时间 | 200-500ms |
| 首次启动预热时间 | 5-10s |
| 最大并发请求 | 取决于服务器配置 |
| 支持图像格式 | jpg、png |

---

## 反馈与支持

如遇问题或有改进建议，请联系开发团队。
