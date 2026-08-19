#!/bin/bash
# =============================================================
# 数智高原本草 — 生产部署脚本
# 用法: bash deploy.sh
# =============================================================
set -e

APP_DIR="/opt/ethnic-medicine"
VENV_DIR="$APP_DIR/venv"
LOG_DIR="$APP_DIR/logs"

echo "=== 1. 创建目录 ==="
mkdir -p "$LOG_DIR" "$APP_DIR/static/uploads" "$APP_DIR/static/videos"

echo "=== 2. 安装依赖 ==="
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi
source "$VENV_DIR/bin/activate"
pip install -r requirements.txt
pip install gunicorn

echo "=== 3. 编译前端 CSS ==="
npm install --production
npm run build

echo "=== 4. 检查 .env 配置 ==="
if [ ! -f "$APP_DIR/.env" ]; then
    echo "[ERROR] 缺少 .env 文件！请复制 .env.example 并填写配置"
    exit 1
fi
# 检查关键配置
source "$APP_DIR/.env"
if [ -z "$SECRET_KEY" ] || [ "$SECRET_KEY" = "default_insecure_key" ]; then
    echo "[WARN] SECRET_KEY 不安全，生成随机密钥..."
    echo "SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> "$APP_DIR/.env"
fi
if [ -z "$ENVIRONMENT_API_KEY" ] || [ "$ENVIRONMENT_API_KEY" = "your-secret-api-key-2026" ]; then
    echo "[WARN] ENVIRONMENT_API_KEY 不安全，生成随机密钥..."
    echo "ENVIRONMENT_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(16))')" >> "$APP_DIR/.env"
fi

echo "=== 5. 安装 systemd 服务 ==="
sudo cp "$APP_DIR/deploy/ethnic-medicine.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable ethnic-medicine

echo "=== 6. 启动服务 ==="
sudo systemctl restart ethnic-medicine
sleep 2
sudo systemctl status ethnic-medicine --no-pager

echo ""
echo "=== 部署完成 ==="
echo "Gunicorn: http://127.0.0.1:8000"
echo "日志: $LOG_DIR/gunicorn_access.log"
echo ""
echo "下一步:"
echo "  1. 配置 Nginx: sudo cp deploy/nginx.conf /etc/nginx/sites-available/ethnic-medicine"
echo "  2. 启用站点: sudo ln -s /etc/nginx/sites-available/ethnic-medicine /etc/nginx/sites-enabled/"
echo "  3. 测试配置: sudo nginx -t"
echo "  4. 重载:     sudo nginx -s reload"
echo "  5. 获取 SSL: sudo certbot --nginx -d your-domain.com"
echo "  6. 启用 Secure Cookie: 在 .env 中添加 SESSION_SECURE=true"
