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
/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/
├── 20260429_143022_a1b2c3d4/           # OCR 请求
│   ├── image.jpg
│   ├── task.json
│   └── request_info.json              # 🆕 请求人信息
├── 20260429_143024_e5f6g7h8/           # VL 请求
│   ├── image.jpg
│   ├── task.json
│   ├── request_info.json              # 🆕 请求人信息
│   └── vl_api/                         # VL API 缓存子目录
│       ├── payload.json
│       ├── response.json
│       └── metadata.json
└── ...
```

### VL 请求示例详解

对于 VL（Vision Language）模型请求，缓存结构如下：

```
/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_143024_e5f6g7h8/
├── image.jpg                    # 输入图像（由 cache_input_image 创建）
├── task.json                    # 任务信息（project/device/task）
├── request_info.json            # 请求人详细信息（新增）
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
  "device": "万用表#287C#Fluke",
  "task": "1",
  "image_shape": [1080, 1920, 3]
}
```

### request_info.json (新增)
- 请求人的详细信息，用于审计和追踪
- 结构示例：
```json
{
  "timestamp": "2026-04-29T14:30:22.123456",
  "ip_address": "192.168.1.100",
  "port": 54321,
  "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
  "accept_language": "zh-CN,zh;q=0.9,en;q=0.8",
  "accept_encoding": "gzip, deflate, br",
  "content_type": "multipart/form-data; boundary=----...",
  "content_length": "2048576",
  "host": "localhost:8001",
  "x_forwarded_for": "10.0.0.1",
  "x_real_ip": "10.0.0.1",
  "x_client_id": "mobile-app-v2",
  "x_user_id": "user_12345",
  "headers": {
    "connection": "keep-alive",
    "cache-control": "no-cache",
    "accept": "*/*"
  }
}
```

**字段说明：**
- `ip_address` - 客户端 IP 地址（若在代理后，参考 `x_forwarded_for` 或 `x_real_ip`）
- `port` - 客户端端口
- `user_agent` - 客户端浏览器或应用信息
- `accept_language` - 客户端语言偏好
- `x_forwarded_for` / `x_real_ip` - 代理后的真实 IP（如果有）
- `x_client_id` / `x_user_id` - 自定义客户端或用户标识符（如果发送）
- `headers` - 其他 HTTP 头信息（敏感头如 Authorization 已排除）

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
- ✓ 缓存目录已迁移到仓库外的调试目录，默认不会随仓库提交

## 调试用途

可以使用缓存数据进行以下调试：

### 请求级调试
- **验证输入图像** - 检查 `image.jpg` 确认发送的图像
- **追踪任务信息** - 检查 `task.json` 中的 project/device/task 参数
- **审计请求人** - 检查 `request_info.json` 中的 IP、用户代理等
- **追踪请求历史** - 按时间戳遍历新缓存目录，关联请求人信息

### VL API 级调试 (仅 VL 请求)
- **验证 VL 请求参数** - 检查 `vl_api/payload.json` 中的配置
- **分析 VL 响应** - 检查 `vl_api/response.json` 中的结果或错误
- **性能分析** - 使用 `vl_api/metadata.json` 中的时间戳

## 性能影响

- 缓存操作在后台执行，不阻塞主流程
- 缓存失败不会中断请求处理（仅记录 warning 日志）
- 磁盘空间：每个请求约 50KB ~ 500KB（取决于图像大小）
- 可定期清理新缓存目录下超过一定时间的旧请求

## 配置

无需额外配置。缓存机制自动启用：

- **请求层缓存路径**：`/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/`
- **触发时机**：每个 `/v1/iqc/infer` 请求
- **日志输出**：INFO 级别日志记录缓存位置

## 相关代码文件

- [services/request_cache.py](services/request_cache.py) - 请求级缓存实现
- [services/vl_client.py](services/vl_client.py) - VL API 缓存实现
- [pipeline_service_app.py](pipeline_service_app.py) - 在路由中集成缓存
- [.gitignore](.gitignore) - 排除 cache 目录

