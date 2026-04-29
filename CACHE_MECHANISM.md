# VL API Request Caching

## 功能说明

VL (Vision Language) API 请求缓存机制用来记录每一个向外部VL服务发送的请求，包括输入图像、请求载荷、响应数据和元数据。

## 缓存结构

每个VL API请求在本地缓存目录创建一个独立的子目录：

```
cache/
├── 20260429_143022_a1b2c3d4/
│   ├── input.jpg           # 输入图像（原始格式）
│   ├── request.json        # 请求载荷（file字段缩略）
│   ├── response.json       # API响应数据
│   └── metadata.json       # 请求元数据
├── 20260429_143024_e5f6g7h8/
│   ├── input.jpg
│   ├── request.json
│   ├── response.json
│   └── metadata.json
└── ...
```

## 文件说明

### input.jpg
- 经过JPEG编码的输入图像
- 用于验证发送给VL API的实际图像内容
- 大小取决于图像分辨率

### request.json
- VL API POST请求的JSON载荷
- `file` 字段被缩略为 `<base64 image, {长度} chars>` 以节省空间
- 保留其他所有参数如 `visualize`, `useLayoutDetection` 等

### response.json
- VL API返回的完整JSON响应
- 包括 `errorCode`, `errorMsg`, `result` 等字段
- 用于调试API错误或验证返回数据

### metadata.json
- 请求的时间戳、请求ID、图像尺寸等
- 结构示例：
```json
{
  "timestamp": "2026-04-29T14:30:22.123456",
  "request_id": "20260429_143022_a1b2c3d4",
  "image_shape": [1080, 1920, 3],
  "request_keys": ["logId", "file", "fileType", ...],
  "response_errorCode": 0,
  "cache_path": "/home/hanchuanyi/workspace/IQC/pipeline_IQC/cache/20260429_143022_a1b2c3d4"
}
```

## 时间戳和UUID设计

每个缓存目录名采用 `YYYYMMDD_HHMMSS_<UUID前8位>` 格式：

- **YYYYMMDD_HHMMSS** - 请求时间（精确到秒）
- **<UUID前8位>** - 随机UUID（防止同秒内重复）

这种设计确保：
1. 按时间顺序排列（便于审计）
2. 高并发时不会重名（UUID唯一性）
3. 文件夹名称可读且易于检索

## 自动化行为

- ✓ 缓存自动创建（无需手动配置）
- ✓ 每个请求自动保存所有相关文件
- ✓ 缓存失败时仅记录警告（不中断主流程）
- ✓ `cache/` 目录已添加到 `.gitignore`（不会提交到版本控制）

## 调试用途

可以使用缓存数据进行以下调试：

1. **验证输入图像** - 检查 `input.jpg` 确认发送的图像正确
2. **审计请求参数** - 检查 `request.json` 中的所有配置
3. **分析API响应** - 检查 `response.json` 中的错误或数据
4. **追踪请求历史** - 按时间戳遍历 `cache/` 目录
5. **性能分析** - 使用 `metadata.json` 中的时间戳计算处理时间

## 性能影响

- 缓存操作异步执行，发生在API响应接收之后
- 缓存失败不会影响主流程（仅记录warning日志）
- 磁盘空间：每个请求约 100KB ~ 500KB（取决于图像大小）
- 可定期清理 `cache/` 目录下超过一定时间的旧请求

## 配置

无需额外配置。缓存机制在 `services/vl_client.py` 中自动启用：

- 缓存路径：当前工作目录下的 `cache/` 子目录
- 触发时机：每个成功的VL API调用之后
- 日志输出：DEBUG级别的日志记录缓存位置

## 测试

运行测试脚本验证缓存机制：

```bash
cd /home/hanchuanyi/workspace/IQC/pipeline_IQC
python test_vl_cache.py
```

注意：测试脚本使用了一个无效的URL来演示缓存结构。要用真实VL API测试，需更新配置中的 `url` 字段。
