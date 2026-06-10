# 请求人信息记录功能

## 功能概述

现在服务会自动记录每个外部请求的详细信息，包括：

✅ **网络信息** - IP 地址、端口号  
✅ **客户端信息** - User-Agent、浏览器类型、操作系统  
✅ **请求偏好** - 语言、编码格式、代理信息  
✅ **自定义标识** - 客户端 ID、用户 ID（如有）  
✅ **完整审计** - 所有 HTTP 头信息（敏感头除外）  

## 缓存文件结构

每个请求在 `/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/YYYYMMDD_HHMMSS_UUID/` 下保存：

```
/home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_173400_85097a10/
├── image.jpg              # 输入图像
├── task.json              # 任务信息 (project/device/task)
├── request_info.json      # 🆕 请求人详细信息
└── vl_api/                # (仅 VL 请求)
    ├── payload.json
    ├── response.json
    └── metadata.json
```

## request_info.json 包含的信息

| 字段 | 说明 | 示例 |
|------|------|------|
| `timestamp` | 请求时间 | `2026-04-29T14:30:22.123456` |
| `ip_address` | 客户端 IP | `192.168.1.100` |
| `port` | 客户端端口 | `54321` |
| `user_agent` | 浏览器信息 | `Mozilla/5.0 ... Chrome/120.0` |
| `accept_language` | 语言偏好 | `zh-CN,zh;q=0.9,en;q=0.8` |
| `x_forwarded_for` | 代理后的 IP | `10.0.0.1` |
| `x_real_ip` | 真实 IP（某些代理） | `10.0.0.1` |
| `x_client_id` | 自定义客户端 ID | `mobile-app-v2.1.0` |
| `x_user_id` | 自定义用户 ID | `user_12345` |
| `headers` | 其他 HTTP 头 | `{...}` |

## 代码修改

### 1. pipeline_service_app.py
```python
# 导入 Request
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request

# 在路由中注入 request 参数
@app.post("/v1/iqc/infer", summary="图像识别推理")
async def infer(
    request: Request,  # 🆕 获取请求对象
    image: UploadFile = File(...),
    task: str = Form(...),
):
    # ...
    # 缓存时传入请求对象
    cache_input_image(img_orig, task_data, request)  # 🆕 新增参数
```

### 2. services/request_cache.py
```python
def cache_input_image(image_bgr, task_data: dict, request=None) -> None:
    """保存请求人信息到 request_info.json"""
    # ...
    request_info = _extract_request_info(request, now)
    # ...

def _extract_request_info(request, timestamp: datetime) -> dict:
    """从 FastAPI Request 对象提取詳細信息"""
    # 提取 IP、端口、User-Agent、自定义头等
    # 敏感头（Authorization、Cookie）已排除
```

## 查看请求人信息

### 命令行查看

#### 1. 查看所有请求的审计日志
```bash
python audit_requester_info.py
```

输出示例：
```
[请求 #1] 20260429_143022_a1b2c3d4
  📅 时间: 2026-04-29T14:30:22.123456
  📍 来源 IP: 192.168.1.100
  🖥️  浏览器: Mozilla/5.0 (Windows NT 10.0; Win64; x64)...
  🎯 任务: iqc/万用表#287C#Fluke/1
  🖼️  图像尺寸: [1080, 1920, 3]
  🔀 代理后 IP: 10.0.0.1
  🆔 客户端 ID: mobile-app-v2
  👤 用户 ID: user_12345
```

#### 2. 查看特定请求的完整信息
```bash
python audit_requester_info.py 20260429_143022_a1b2c3d4
```

#### 3. 手动查看 JSON
```bash
# 查看请求信息
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_173400_85097a10/request_info.json | python -m json.tool

# 查看任务信息
cat /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_173400_85097a10/task.json | python -m json.tool

# 查看输入图像
file /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/20260429_173400_85097a10/image.jpg
```

## 审计用例

### 1. 追踪特定用户的所有请求
```bash
grep -r "x_user_id.*user_12345" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json
```

### 2. 识别特定 IP 的访问
```bash
grep -r "ip_address.*192.168" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json | wc -l
```

### 3. 统计访问来源
```bash
for dir in /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json; do
  grep '"ip_address"' "$dir" | sed 's/.*: "\([^"]*\)".*/\1/'
done | sort | uniq -c | sort -nr
```

### 4. 监控异常客户端
```bash
grep -r "x_client_id.*suspicious" /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/request_info.json
```

### 5. 分析性能问题
```bash
# 找出最大的请求
for dir in /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/*/; do
  size=$(grep '"content_length"' "$dir/request_info.json" 2>/dev/null)
  echo "$(basename $dir): $size"
done | sort -t: -k2 -rn | head -10
```

## 相关文档

| 文档 | 说明 |
|------|------|
| [CACHE_MECHANISM.md](CACHE_MECHANISM.md) | 缓存机制详细说明 |
| [CACHE_QUICK_REF.md](CACHE_QUICK_REF.md) | 快速参考卡 |
| [REQUESTER_INFO_GUIDE.md](REQUESTER_INFO_GUIDE.md) | 请求人信息审计指南 |
| [audit_requester_info.py](audit_requester_info.py) | 审计脚本 |

## 隐私和安全

✅ **已排除** - Authorization、Cookie、X-API-Key 等敏感信息  
✅ **已保留** - IP、User-Agent（必要的审计信息）  
⚠️ **建议** - 定期清理过期缓存，限制缓存目录权限  

## 自动清理示例

删除 30 天前的缓存：
```bash
find /home/hanchuanyi/workspace/data/IQC/debug_cache/pipeline_IQC/calling_in_cache/ -type d -mtime +30 -exec rm -rf {} + 2>/dev/null
```

## 总结

| 项目 | 状态 |
|------|------|
| 请求层缓存（所有请求）| ✅ 完成 |
| 请求人信息记录 | ✅ 完成 |
| 审计脚本 | ✅ 完成 |
| 文档和指南 | ✅ 完成 |
| 隐私考虑 | ✅ 完成 |

