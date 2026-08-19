# 数智高原本草 — 民族医药数字化平台

> 面向民族医药标本数字化、知识科普与智能问答的综合性 Web 平台，融合标本管理、OCR 识别、语音检索、AI 问答、环境监测于一体。

## 功能特性

平台共包含 **10 个功能模块**，覆盖标本全生命周期管理与民族医药知识服务：

| 模块 | 说明 |
|------|------|
| 用户认证 | 注册 / 登录 / 角色分级（学生 · 教师 · 管理员），注册码自动分权 |
| 标本管理 | 腊叶标本 / 药材标本 / 滴胶标本的录入、采集记录、审核流程、二维码生成 |
| OCR 识别 | 百度 OCR + PaddleOCR 双引擎，腊叶标本文字智能解析，逐字段正则匹配 |
| 语音识别 | 语音输入 → 文本提取 → 标本智能匹配 |
| AI 智能问答 | 轻量 RAG 多源加权检索（文档 / 植物 / 药材 / 腊叶 / 视频）+ 大模型引用问答 |
| 科普知识 | 植物知识库、科普视频管理与展示 |
| 自诊记录 | 个人用药记录管理 |
| 环境监测 | MQTT 传感器数据接入，温湿度实时图表与历史趋势 |
| 管理后台 | 用户管理、内容审核、统计数据 |
| REST API | 对外接口服务 |

## 技术栈

**后端**
- Python 3.x · Flask 3.0.3 · Flask-Login
- mysql-connector-python（MySQL 官方驱动，连接池化）
- python-dotenv（环境变量管理）

**前端**
- HTML5 · Jinja2 模板引擎
- Tailwind CSS（青绿色主题，响应式适配移动端）
- FontAwesome 6 图标 · 原生 JavaScript

**数据库**
- MySQL 8.0（遵循第三范式 3NF 设计）

**AI / 智能能力**
- 百度 OCR（`baidu-aip`）+ PaddleOCR（`opencv-python`）双引擎文字识别
- DashScope 通义千问（`dashscope`）AI 问答
- edge-tts 语音合成
- pypinyin 拼音检索

**其他**
- qrcode（标本专属二维码）· paho-mqtt（传感器通信）· gunicorn（生产部署）

## 项目结构

```
New_Ethnic_Medicine/
├── app.py                      # Flask 应用入口
├── wsgi.py                     # 生产 WSGI 入口
├── requirements.txt            # Python 依赖
├── .env.example                # 环境变量模板
├── modules/                    # 后端蓝图与模型
│   ├── auth.py / specimen/ / admin.py / ocr.py
│   ├── environment.py / science.py / self_medical.py
│   ├── voice.py / ai_chat.py / api/
│   ├── models/                 # 按领域拆分的数据模型
│   ├── services/               # 业务服务（RAG 检索等）
│   ├── database.py             # MySQL 连接池
│   ├── config.py               # 配置管理
│   └── permissions.py          # RBAC 权限装饰器
├── templates/                  # Jinja2 模板
├── static/                     # 静态资源（CSS / JS / 图片 / 上传）
├── sql/                        # 数据库脚本
│   ├── ethnic_medicine_db_utf8mb4.sql   # 全库导出
│   ├── v3_upgrade.sql                  # RBAC 等升级脚本
│   └── migrations/                     # 增量迁移
├── scripts/                    # 工具脚本
│   ├── specimen_import/        # 标本导入流水线
│   └── oneoff/                 # 一次性维护脚本
├── deploy/                     # 部署配置（Nginx / Gunicorn / systemd）
├── docs/                       # 项目文档（E-R 图 / 数据字典 / 技术说明）
└── logs/                       # 运行日志
```

## 快速开始

> 队员请先阅读 [队友部署配置指南](docs/TEAMMATE_SETUP.md)，包含 `.env` 密钥获取、视频/上传文件拷贝等关键步骤。

### 环境要求

- Python 3.9+
- MySQL 8.0+
- Node.js 18+（可选，仅前端 Tailwind 构建需要）

### 安装步骤

```bash
# 1. 克隆仓库
git clone https://github.com/Bahamut513/Finally_Ethnic_Medicine.git
cd Finally_Ethnic_Medicine

# 2. 创建并激活虚拟环境
python -m venv venv
# Windows
venv\Scripts\activate
# Linux / macOS
source venv/bin/activate

# 3. 安装依赖
pip install -r requirements.txt

# 4. 配置环境变量
cp .env.example .env
# 编辑 .env，填入数据库密码等实际值

# 5. 初始化数据库
mysql -u root -p < sql/ethnic_medicine_db_utf8mb4.sql
mysql -u root -p ethnic_medicine_db < sql/v3_upgrade.sql

# 6. 启动应用
python app.py
```

访问 http://127.0.0.1:5000 即可使用。

### 配置说明

复制 `.env.example` 为 `.env`，按需填写：

| 变量 | 说明 | 是否必填 |
|------|------|---------|
| `SECRET_KEY` | Flask 会话密钥（`secrets.token_hex(32)` 生成） | 必填 |
| `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` | MySQL 连接信息 | 必填 |
| `BAIDU_OCR_APP_ID` / `BAIDU_OCR_API_KEY` / `BAIDU_OCR_SECRET_KEY` | 百度 OCR 凭证 | 可选（不填则跳过 OCR） |
| `DEEPSEEK_API_KEY` | AI 问答模型密钥 | 可选（不填则离线演示模式） |
| `DASHSCOPE_API_KEY` | 语音识别密钥 | 可选 |
| `ENVIRONMENT_API_KEY` | 传感器通信密钥 | 可选 |
| `SESSION_SECURE` | HTTPS Secure Cookie（生产环境设 `true`） | 可选 |

## 默认账号

| 角色 | 账号 | 密码 |
|------|------|------|
| 管理员 | admin | 123456 |

**注册码自动分权**：注册时填写邀请码自动分配角色
- 留空 / 填错 → 学生（Student）
- `TEA2025` → 教师（Teacher）
- `ADM8888` → 管理员（Admin）

## 部署说明

生产环境推荐 Nginx + Gunicorn + MySQL 架构，配置文件位于 `deploy/`：

- `deploy/gunicorn.conf.py` — Gunicorn 工作进程配置
- `deploy/nginx.conf` — Nginx 反向代理配置
- `deploy/ethnic-medicine.service` — systemd 服务单元
- `deploy/deploy.sh` — 一键部署脚本

详见 [deploy/](deploy/) 目录。

## 文档

`docs/` 目录包含项目设计文档：
- E-R 图与数据库设计总结
- 数据字典
- 技术栈说明
- 标本实物图片

## 安全特性

- **参数化查询**：所有 SQL 使用 `%s` 占位符，表名 / 列名插值处加白名单校验
- **会话加固**：`HTTPONLY` + `SameSite=Lax` 防 XSS / CSRF，生产环境支持 Secure Cookie
- **文件上传安全**：UUID 重命名，防止路径攻击与文件名冲突
- **RBAC 权限**：基于角色的访问控制，权限校验整合为装饰器
- **密钥外置**：所有敏感配置通过环境变量读取，不硬编码

## 开发规范

- 日志统一使用 `current_app.logger`（应用上下文内）或 `logging` 模块（启动期），不使用 `print`
- 大型蓝图按领域拆分子目录（如 `specimen/`）
- 数据模型按领域拆分至 `modules/models/`
- 数据库脚本存放于 `sql/`，增量迁移存放于 `sql/migrations/`
