#!/usr/bin/env python3
"""
缓存审计示例：查看请求人信息

演示如何查看和分析缓存中的请求人详细信息（IP、User-Agent等）
"""

import json
from pathlib import Path
from typing import Optional

try:
    from pipeline_IQC.services.cache_paths import CACHE_ROOT
except ImportError:
    try:
        from services.cache_paths import CACHE_ROOT
    except ImportError:
        from IQC.pipeline_IQC.services.cache_paths import CACHE_ROOT


def print_requester_audit(cache_dir: Optional[Path] = None):
    """打印请求人审计信息"""
    
    if cache_dir is None:
        cache_dir = CACHE_ROOT
    
    if not cache_dir.exists():
        print(f"❌ 缓存目录不存在: {cache_dir}")
        print("运行服务后，缓存目录将自动创建。")
        return
    
    print("\n" + "=" * 80)
    print("IQC Pipeline 请求人审计日志")
    print("=" * 80)
    
    # 收集所有请求
    request_dirs = sorted([d for d in cache_dir.iterdir() if d.is_dir()])
    
    if not request_dirs:
        print("⚠️  暂无缓存数据")
        return
    
    print(f"\n📊 发现 {len(request_dirs)} 个请求\n")
    
    for idx, req_dir in enumerate(request_dirs, 1):
        request_id = req_dir.name
        
        # 读取任务信息
        task_file = req_dir / "task.json"
        task_info = {}
        if task_file.exists():
            with open(task_file, encoding="utf-8") as f:
                task_info = json.load(f)
        
        # 读取请求人信息
        req_info_file = req_dir / "request_info.json"
        req_info = {}
        if req_info_file.exists():
            with open(req_info_file, encoding="utf-8") as f:
                req_info = json.load(f)
        
        # 打印请求信息
        print(f"[请求 #{idx}] {request_id}")
        print(f"  📅 时间: {task_info.get('timestamp', 'N/A')}")
        print(f"  📍 来源 IP: {req_info.get('ip_address', 'N/A')}")
        print(f"  🖥️  浏览器: {req_info.get('user_agent', 'N/A')[:70]}...")
        print(f"  🎯 任务: {task_info.get('project')}/{task_info.get('device')}/{task_info.get('task')}")
        print(f"  🖼️  图像尺寸: {task_info.get('image_shape')}")
        
        # 显示更多详细信息
        if req_info.get('x_forwarded_for'):
            print(f"  🔀 代理后 IP: {req_info['x_forwarded_for']}")
        if req_info.get('x_client_id'):
            print(f"  🆔 客户端 ID: {req_info['x_client_id']}")
        if req_info.get('x_user_id'):
            print(f"  👤 用户 ID: {req_info['x_user_id']}")
        
        # 检查 VL API 交互
        vl_api_dir = req_dir / "vl_api"
        if vl_api_dir.exists():
            vl_metadata_file = vl_api_dir / "metadata.json"
            if vl_metadata_file.exists():
                with open(vl_metadata_file, encoding="utf-8") as f:
                    vl_meta = json.load(f)
                print(f"  🔌 VL API 调用: 成功 (错误码: {vl_meta.get('response_errorCode')})")
        
        print()
    
    # 统计信息
    print("=" * 80)
    print("📈 统计信息")
    print("=" * 80)
    
    # IP 统计
    ip_counts = {}
    ua_counts = {}
    project_counts = {}
    
    for req_dir in request_dirs:
        req_info_file = req_dir / "request_info.json"
        task_file = req_dir / "task.json"
        
        if req_info_file.exists():
            with open(req_info_file, encoding="utf-8") as f:
                req_info = json.load(f)
                ip = req_info.get('ip_address', 'unknown')
                ip_counts[ip] = ip_counts.get(ip, 0) + 1
                
                ua = req_info.get('user_agent', 'unknown')
                if ua and ua != 'unknown':
                    ua = ua.split('/')[0][:30]  # 简化 User-Agent
                ua_counts[ua] = ua_counts.get(ua, 0) + 1
        
        if task_file.exists():
            with open(task_file, encoding="utf-8") as f:
                task_info = json.load(f)
                project = task_info.get('project', 'unknown')
                project_counts[project] = project_counts.get(project, 0) + 1
    
    print("\n🌍 按 IP 统计:")
    for ip, count in sorted(ip_counts.items(), key=lambda x: -x[1]):
        print(f"  {ip:30} {count:3} 个请求")
    
    print("\n🌐 按浏览器统计:")
    for ua, count in sorted(ua_counts.items(), key=lambda x: -x[1])[:5]:
        print(f"  {ua:30} {count:3} 个请求")
    
    print("\n🎯 按项目统计:")
    for project, count in sorted(project_counts.items(), key=lambda x: -x[1]):
        print(f"  {project:30} {count:3} 个请求")
    
    print("\n" + "=" * 80)
    print("💡 更多信息查看 CACHE_MECHANISM.md 或 CACHE_QUICK_REF.md")
    print("=" * 80 + "\n")


def show_specific_request(request_id: str):
    """显示特定请求的完整信息"""
    cache_dir = CACHE_ROOT
    req_dir = cache_dir / request_id
    
    if not req_dir.exists():
        print(f"❌ 请求 {request_id} 不存在")
        return
    
    print("\n" + "=" * 80)
    print(f"📋 请求详情: {request_id}")
    print("=" * 80 + "\n")
    
    # 任务信息
    task_file = req_dir / "task.json"
    if task_file.exists():
        print("【任务信息】")
        with open(task_file, encoding="utf-8") as f:
            print(json.dumps(json.load(f), indent=2, ensure_ascii=False))
        print()
    
    # 请求人信息
    req_info_file = req_dir / "request_info.json"
    if req_info_file.exists():
        print("【请求人信息】")
        with open(req_info_file, encoding="utf-8") as f:
            print(json.dumps(json.load(f), indent=2, ensure_ascii=False))
        print()
    
    # VL API 信息
    vl_api_dir = req_dir / "vl_api"
    if vl_api_dir.exists():
        print("【VL API 交互信息】")
        
        vl_meta_file = vl_api_dir / "metadata.json"
        if vl_meta_file.exists():
            with open(vl_meta_file, encoding="utf-8") as f:
                print("Metadata:")
                print(json.dumps(json.load(f), indent=2, ensure_ascii=False))
        print()
    
    print("=" * 80 + "\n")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        # 显示特定请求
        show_specific_request(sys.argv[1])
    else:
        # 显示所有请求的审计日志
        print_requester_audit()
