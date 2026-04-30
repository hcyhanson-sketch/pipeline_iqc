# 请求人信息审计示例

## 缓存文件示例

### request_info.json (新增)

```json
{
  "timestamp": "2026-04-29T14:30:22.123456",
  "ip_address": "192.168.1.100",
  "port": 54321,
  "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
  "accept_language": "zh-CN,zh;q=0.9,en;q=0.8",
  "accept_encoding": "gzip, deflate, br",
  "content_type": "multipart/form-data; boundary=----WebKitFormBoundary...",
  "content_length": "2048576",
  "host": "localhost:8001",
  "x_forwarded_for": "10.0.0.1",
  "x_real_ip": "10.0.0.1",
  "x_client_id": "mobile-app-v2.1.0",
  "x_user_id": "user_12345",
  "headers": {
    "connection": "keep-alive",
    "cache-control": "no-cache",
    "accept": "*/*",
    "sec-fetch-site": "same-origin",
    "sec-fetch-mode": "cors"
  }
}
```

## 字段解释

### 基础网络信息
- **timestamp** - 请求时间戳 (ISO 8601 格式)
- **ip_address** - 客户端 IP 地址
- **port** - 客户端端口号

### 客户端信息
- **user_agent** - 客户端浏览器/应用信息
  - 包含操作系统、浏览器类型、版本等
  - 示例: `Mozilla/5.0 ... Chrome/120.0`

### 请求偏好信息
- **accept_language** - 客户端语言偏好
  - 示例: `zh-CN,zh;q=0.9,en;q=0.8` (优先中文)
- **accept_encoding** - 支持的压缩格式
  - 示例: `gzip, deflate, br`

### 内容信息
- **content_type** - 请求内容类型
  - 示例: `multipart/form-data` (文件上传)
- **content_length** - 请求体大小（字节）
- **host** - 目标主机

### 代理信息
- **x_forwarded_for** - 原始客户端 IP（经过代理）
- **x_real_ip** - 真实客户端 IP（某些代理使用）
- 注意：在代理后，这些字段比 `ip_address` 更可靠

### 自定义标识
- **x_client_id** - 客户端应用 ID（如移动应用版本）
- **x_user_id** - 用户 ID（如果在请求中提供）

### 其他头信息
- **headers** - 所有其他 HTTP 头
- 敏感头（Authorization、Cookie 等）已被排除

## 审计用途

### 1. 追踪特定用户
```bash
# 找出用户 12345 的所有请求
grep -r "x_user_id.*12345" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json

# 查看结果
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_143022_a1b2c3d4/request_info.json
```

### 2. 识别异常访问
```bash
# 找出特定 IP 的所有请求
grep -r "ip_address.*192.168.1" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json

# 统计按 IP 访问次数
for dir in /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/; do 
  grep '"ip_address"' "$dir/request_info.json" 2>/dev/null
done | sort | uniq -c | sort -nr
```

### 3. 监控代理访问
```bash
# 找出所有经过代理的请求
grep -l "x_forwarded_for" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json

# 查看真实 IP 与代理 IP 的映射
for dir in /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/; do
  echo "=== $(basename $dir) ==="
  grep -E '"(ip_address|x_forwarded_for)"' "$dir/request_info.json" 2>/dev/null
done
```

### 4. 应用版本追踪
```bash
# 统计各客户端应用版本的使用情况
grep '"x_client_id"' /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json | \
  sed 's/.*: "\([^"]*\)".*/\1/' | \
  sort | uniq -c | sort -nr
```

### 5. 性能分析
```bash
# 找出大请求（超过 10MB）
for dir in /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/; do
  size=$(grep '"content_length"' "$dir/request_info.json" 2>/dev/null | \
         sed 's/.*: "\([^"]*\)".*/\1/')
  if [ ! -z "$size" ] && [ "$size" -gt 10485760 ]; then
    echo "$(basename $dir): $((size / 1048576))MB"
  fi
done
```

## 使用审计脚本

### 查看所有请求的审计日志
```bash
python audit_requester_info.py
```

输出示例：
```
[请求 #1] 20260429_143022_a1b2c3d4
  📅 时间: 2026-04-29T14:30:22.123456
  📍 来源 IP: 192.168.1.100
  🖥️  浏览器: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit...
  🎯 任务: iqc/万用表#287C#Fluke/1
  🖼️  图像尺寸: [1080, 1920, 3]
  🔀 代理后 IP: 10.0.0.1
  🆔 客户端 ID: mobile-app-v2
```

### 查看特定请求的完整信息
```bash
python audit_requester_info.py 20260429_143022_a1b2c3d4
```

## 隐私和安全考虑

### 敏感信息处理
- ✅ **已排除** - Authorization、Cookie、API Key 等敏感头
- ✅ **已保留** - IP 地址、User-Agent（用于审计）
- ⚠️ **注意** - 如果客户端在自定义头中传递密钥，也会被记录

### 建议做法
1. 教育客户端不要在请求头中传递密钥
2. 定期清理过期缓存：`rm -rf /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/old_date`
3. 对敏感环境限制 cache 目录的读权限
4. 定期审计异常访问模式

## 与 GDPR 合规

如果您的服务受 GDPR 约束：
1. **告知用户** - 在服务条款中说明请求被记录
2. **保留期限** - 设置自动删除策略（如 30 天后删除）
3. **访问权限** - 限制谁能查看缓存数据
4. **用户请求** - 实现数据删除接口以响应 GDPR 删除请求

示例清理脚本（删除 30 天前的缓存）：
```bash
#!/bin/bash
find /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/ -type d -mtime +30 -exec rm -rf {} + 2>/dev/null
```
