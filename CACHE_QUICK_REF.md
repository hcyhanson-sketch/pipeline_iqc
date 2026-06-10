# 请求缓存快速参考

## 概述

**任何外部请求进来时，都自动保存到 `/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/` 目录**

不仅仅是 VL 模型，OCR 等所有请求都有缓存记录。

## 缓存目录结构

```
/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/
├── image.jpg                    # 输入图像 (所有请求)
├── task.json                    # 任务信息 (所有请求)
├── request_info.json            # 请求人详细信息 (所有请求) 🆕
└── vl_api/                      # VL API 交互 (仅 VL 请求)
    ├── payload.json
    ├── response.json
    └── metadata.json
```

## 关键代码位置

| 功能 | 文件 | 函数 |
|------|------|------|
| 请求级缓存 | `services/request_cache.py` | `cache_input_image()` |
| VL API 缓存 | `services/vl_client.py` | `_cache_vl_api_interaction()` |
| 路由集成 | `pipeline_service_app.py` | `infer()` 第 4.5 步 |

## 工作流程

```python
# /v1/iqc/infer 请求处理流程

# 1. 解析、路由、获取模板（原有流程）
task_data = parse_task(task)
profile = resolve_profile(task_data, config)
template_path = resolve_template_path(...)

# 2. 解码图像
img_orig = cv2.imdecode(...)

# 3. 🆕 缓存输入 ← 关键新增
cache_input_image(img_orig, task_data)
# → /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/
#   ├─ image.jpg
#   └─ task.json

# 4. 执行流水线（原有流程）
ctx = PipelineContext(...)
run_stages(ctx)  # 可能调用 VL API
# → 若调用 VL API，则自动保存到
#   /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/vl_api/
```

## 自动缓存的内容

### 请求层（所有请求）
- ✓ `image.jpg` - JPEG 编码的输入图像
- ✓ `task.json` - 请求元信息（project/device/task/timestamp/...）
- ✓ `request_info.json` - 请求人信息（IP/User-Agent/端口/语言偏好等） 🆕

### VL API 层（仅 VL 请求）
- ✓ `payload.json` - VL API 请求载荷（file 字段缩略）
- ✓ `response.json` - VL API 完整响应
- ✓ `metadata.json` - VL 请求元数据

## 时间戳和 UUID

目录名格式：`YYYYMMDD_HHMMSS_<UUID前8位>`

**好处：**
- ✓ 按时间排序
- ✓ 高并发不重名（UUID 唯一性）
- ✓ 易于检索和审计

## 查看缓存

```bash
# 列出所有缓存
ls -lh /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/

# 查看特定请求
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_140001_e5f6g7h8/task.json

# 查看 VL API 交互
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_140001_e5f6g7h8/vl_api/payload.json
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_140001_e5f6g7h8/vl_api/response.json
```

## 调试用途

| 需求 | 查看文件 |
|------|---------|
| 验证输入图像 | `image.jpg` |
| 检查任务参数 | `task.json` |
| 查看请求人信息 | `request_info.json` (IP、User-Agent等) 🆕 |
| 查看 VL 请求参数 | `vl_api/payload.json` |
| 分析 VL API 响应 | `vl_api/response.json` |
| 审计请求历史 | `ls -lt /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/` |

## 注意事项

- ✓ **自动启用** - 无需配置，自动缓存所有请求
- ✓ **容错设计** - 缓存失败不中断流程，仅记录警告
- ✓ **不影响性能** - 缓存操作后台进行，不阻塞主流程
- ✓ **已避开版本控制** - 缓存已写入仓库外目录，不会跟随当前仓库提交
- ⚠ **磁盘空间** - 定期清理过期缓存（`rm -rf /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/`）

## 相关文档

- 详细说明：[CACHE_MECHANISM.md](CACHE_MECHANISM.md)
- 架构演示：`python demo_cache_structure.py`
