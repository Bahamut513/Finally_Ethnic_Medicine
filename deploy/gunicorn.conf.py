"""Gunicorn 生产配置"""

import multiprocessing
import os

# 绑定地址（仅监听本地，由 Nginx 反向代理）
bind = os.getenv('GUNICORN_BIND', '127.0.0.1:8000')

# Worker 数量：CPU * 2 + 1
workers = int(os.getenv('GUNICORN_WORKERS', multiprocessing.cpu_count() * 2 + 1))

# Worker 类型
worker_class = 'sync'
threads = int(os.getenv('GUNICORN_THREADS', 2))

# 超时
timeout = int(os.getenv('GUNICORN_TIMEOUT', 120))
graceful_timeout = 30
keepalive = 5

# 日志
accesslog = os.getenv('GUNICORN_ACCESS_LOG', 'logs/gunicorn_access.log')
errorlog = os.getenv('GUNICORN_ERROR_LOG', 'logs/gunicorn_error.log')
loglevel = os.getenv('GUNICORN_LOG_LEVEL', 'info')

# 进程命名
proc_name = 'ethnic-medicine'

# 优雅重启
max_requests = 10000          # 每个 worker 处理 1 万请求后重启（防内存泄漏）
max_requests_jitter = 500    # 随机抖动避免同时重启

# 后台运行
daemon = os.getenv('GUNICORN_DAEMON', 'false').lower() == 'true'
pidfile = 'logs/gunicorn.pid'

# 预加载应用（节省内存，但重启时会断开所有连接）
preload_app = False
