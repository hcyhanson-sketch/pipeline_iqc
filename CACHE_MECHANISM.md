# 请求缓存机制

## 功能说明

本服务采用**分层缓存设计**，为每个外部请求保存完整的交互记录，用于审计、调试和性能分析。

### 缓存层级

1. **请求层缓存** (`services/request_cache.py`)
   - 何时触发：任何外部请求进入 `/v1/iqc/infer` 端点
   - 内容：输入图像 + 任务元数据
   - 目的：记录所有外部访问及其输入

2. **VL API 缓存** (`services/vl_client.py`)
   - 何时触发：调用外部 VL 模型 API 时
   - 内容：VL API 请求载荷 + 响应数据
   - 目的：记录 VL API 交互细节

## 缓存结构

### 请求层缓存 (cache_input_image)

所有外部请求都在顶层创建独立目录：

```
cache/
├── 20260429_143022_a1b2c3d4/           # OCR 请求
│   ├── image.jpg
│   └── task.json
├── 20260429_143024_e5f6g7h8/           # VL 请求
│   ├── image.jpg
│   ├── task.json
│   └── vl_api/                         # VL API 缓存子目录
│       ├── payload.json
│       ├── response.json
│       └── metadata.json
└── ...
```

### VL 请求示例详解

对于 VL（Vision Language）模型请求，缓存结构如下：

```
cache/20260429_143024_e5f6g7h8/
├── image.jpg                    # 输入图像（由 cache_input_image 创建）
├── task.json                    # 任务信息（project/tool/task）
└── vl_api/                      # VL API 交互详情
    ├── payload.json             # VL API 请求负载
    ├── response.json            # VL API 响应数据
    └── metadata.json            # VL 请求元数据
```

## 文件说明

### image.jpg
- 经过 JPEG 编码的输入图像
- 保存在请求顶级目录（所有请求都有）
- 大小取决于图像分辨率

### task.json
- 请求的任务元数据
- 结构示例：
```json
{
  "timestamp": "2026-04-29T14:30:22.123456",
  "request_id": "20260429_143022_a1b2c3d4",
  "project": "iqc",
  "tool": "万用表#287C#Fluke",
  "task": "1",
  "image_shape": [1080, 1920, 3]
}
```

### payload.json (VL API only)
- VL API POST 请求的 JSON 载荷
- `file` 字段被缩略为 `<base64 image, {长度} chars>` 以节省空间
- 保留其他所有参数如 `visualize`, `useLayoutDetection` 等
- 保存在 `vl_api/` 子目录中

### response.json (VL API only)
- VL API 返回的完整 JSON 响应
- 包括 `errorCode`, `errorMsg`, `result` 等字段
- 用于调试 API 错误或验证返回数据
- 保存在 `vl_api/` 子目录中

### metadata.json (VL API only)
- VL API 请求的时间戳、请求 ID、图像尺寸等
- 结构示例：
```json
{
  "timestamp": "2026-04-29T14:30:22.123456",
  "request_id": "20260429_143024_e5f6g7h8",
  "image_shape": [1080, 1920, 3],
  "response_errorCode": 0
}
```
- 保存在 `vl_api/` 子目录中

## 时间戳和 UUID 设计

每个缓存目录名采用 `YYYYMMDD_HHMMSS_<UUID前8位>` 格式：

- **YYYYMMDD_HHMMSS** - 请求时间（精确到秒）
- **<UUID前8位>** - 随机 UUID（防止同秒内重复）

这种设计确保：
1. ✓ 按时间顺序排列（便于审计）
2. ✓ 高并发时不会重名（UUID 唯一性）
3. ✓ 文件夹名称可读且易于检索

## 自动化行为

- ✓ 缓存自动创建（无需手动配置）
- ✓ 每个请求自动保存所有相关文件
- ✓ 缓存失败时仅记录警告（不中断主流程）
- ✓ `cache/` 目录已添加到 `.gitignore`（不会提交到版本控制）

## 调试用途

可以使用缓存数据进行以下调试：

### 请求级调试
- **验证输入图像** - 检查 `image.jpg` 确认发送的图像
- **追踪任务信息** - 检查 `task.json` 中的 project/tool/task 参数
- **审计请求历史** - 按时间戳遍历 `cache/` 目录

### VL API 级调试 (仅 VL 请求)
- **验证 VL 请求参数** - 检查 `vl_api/payload.json` 中的配置
- **分析 VL 响应** - 检查 `vl_api/response.json` 中的结果或错误
- **性能分析** - 使用 `vl_api/metadata.json` 中的时间戳

## 性能影响

- 缓存操作在后台执行，不阻塞主流程
- 缓存失败不会中断请求处理（仅记录 warning 日志）
- 磁盘空间：每个请求约 50KB ~ 500KB（取决于图像大小）
- 可定期清理 `cache/` 目录下超过一定时间的旧请求

## 配置

无需额外配置。缓存机制自动启用：

- **请求层缓存路径**：当前工作目录下的 `cache/` 子目录
- **触发时机**：每个 `/v1/iqc/infer` 请求
- **日志输出**：INFO 级别日志记录缓存位置

## 相关代码文件

- [services/request_cache.py](services/request_cache.py) - 请求级缓存实现
- [services/vl_client.py](services/vl_client.py) - VL API 缓存实现
- [pipeline_service_app.py](pipeline_service_app.py) - 在路由中集成缓存
- [.gitignore](.gitignore) - 排除 cache 目录

