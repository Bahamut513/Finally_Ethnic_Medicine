# 队友部署配置指南

> 本文档面向团队成员，说明如何从零搭建「数智高原本草」平台的本地开发环境。

---

## 一、总览：你需要从项目负责人那里获取 3 类文件

| 文件/目录 | 大小 | 说明 |
|-----------|------|------|
| **`.env`** | < 1 KB | 所有 AI 密钥、数据库密码、Mapbox token（Git 不跟踪，必须单独获取） |
| **`static/videos/`** | ~1.7 GB | 科普视频 + 红军视频（98 个 .mp4，被 Git 忽略，需单独拷贝） |
| **`static/uploads/`** | ~1.9 GB | 标本上传图片（腊叶/药材/滴胶标本照片，建议直接拷贝目录） |

> 💡 **为什么不在 GitHub 上？** `.env` 含敏感密钥，`.mp4` 超过 GitHub 100MB 限制，`uploads/` 超过 GitHub LFS 限额。这些文件体积大且非代码，由项目负责人统一管理和分发。

---

## 二、分步配置

### 第 1 步：克隆代码仓库

```bash
git clone https://github.com/Bahamut513/Finally_Ethnic_Medicine.git
cd Finally_Ethnic_Medicine
```

### 第 2 步：安装 Python 依赖

```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Linux / macOS
source venv/bin/activate

pip install -r requirements.txt
```

> ⏳ 依赖安装约需 3-5 分钟，主要是 `opencv-python`（~400MB）和 `torch`（~2GB）。

### 第 3 步：获取 `.env` 配置文件

**这是最关键的一步** — 没有 `.env`，AI 功能、OCR、Mapbox 地图等全部不可用。

#### 3a. 方式 A：直接获取完整 `.env`（推荐）

向项目负责人索取 `.env` 文件，将其放入项目根目录（与 `app.py` 同级）。

`.env` 文件应包含以下所有变量（共 17 行）：

```env
DB_HOST=127.0.0.1
DB_USER=root
DB_PASSWORD=（数据库密码）
DB_NAME=new_ethnic_medicine_db
SECRET_KEY=（随机32位十六进制）
DASHSCOPE_API_KEY=（语音识别密钥）
DEEPSEEK_API_KEY=（AI问答密钥）
DEEPSEEK_MODEL=deepseek-v4-pro
DEEPSEEK_BASE_URL=https://api.deepseek.com
BAIDU_OCR_APP_ID=（百度OCR应用ID）
BAIDU_OCR_API_KEY=（百度OCR API Key）
BAIDU_OCR_SECRET_KEY=（百度OCR Secret Key）
TEACHER_INVITE_CODE=TEA2025
ADMIN_INVITE_CODE=ADM8888
WEATHER_API_KEY=（天气API密钥）
ENVIRONMENT_API_KEY=（传感器通信密钥）
MAPBOX_TOKEN=（Mapbox公开token）
```

#### 3b. 方式 B：逐项填写

如果只获取到部分密钥，可以：

```bash
cp .env.example .env
```

然后编辑 `.env`，填入已获取的密钥。**未填写的密钥对应功能会自动降级**：

| 未填写的密钥 | 受影响功能 | 降级行为 |
|-------------|-----------|---------|
| `DEEPSEEK_API_KEY` | AI 智能问答 | 离线演示模式，返回固定示例回答 |
| `BAIDU_OCR_*` | OCR 文字识别 | 使用 PaddleOCR 本地引擎（精度略低） |
| `DASHSCOPE_API_KEY` | 语音识别 | 跳过语音输入 |
| `MAPBOX_TOKEN` | 红军 3D 地图 | 地图不渲染，其余内容正常显示 |
| `WEATHER_API_KEY` | 天气显示 | 显示固定占位数据 |

### 第 4 步：获取视频文件

向项目负责人索取 `static/videos/` 目录，将其**完整拷贝**到项目对应位置。

```
拷贝源: 项目负责人提供的 videos/ 目录
目标:   Finally_Ethnic_Medicine/static/videos/
```

> 📁 目录结构包含：
> - `covers/` — 44 个视频封面图（.jpg / .png）
> - 根目录 — 98 个 .mp4 视频文件（科普视频 + 红军长征视频）

如果没有视频文件：
- 首页轮播图、红军路线的视频播放按钮将无法播放
- 其他页面（标本库、AI 问答、环境监测等）不受影响

### 第 5 步：获取上传图片（可选但推荐）

向项目负责人索取 `static/uploads/` 目录，将其拷贝到项目对应位置。

如果没有上传图片：
- 标本详情页的高清图片无法显示
- 仍可查看标本的文字信息、列表、搜索等功能

### 第 6 步：初始化数据库

确保已安装 **MySQL 8.0+**，然后：

```bash
# 全库初始化（新建数据库时执行）
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS new_ethnic_medicine_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -u root -p new_ethnic_medicine_db < sql/ethnic_medicine_db_utf8mb4.sql

# 升级脚本（新部署必须执行）
mysql -u root -p new_ethnic_medicine_db < sql/v3_upgrade.sql
```

### 第 7 步：启动应用

```bash
python app.py
```

启动成功后看到：
```
 * Running on http://127.0.0.1:5000
 * Running on http://172.16.34.83:5000
```

访问 http://127.0.0.1:5000 即可。

---

## 三、默认账号

| 角色 | 账号 | 密码 | 说明 |
|------|------|------|------|
| 管理员 | `admin` | `123456` | 全部权限，用于演示 |
| 教师 | 自行注册 | 自行设置 | 注册时填邀请码 `TEA2025` 自动分配 |
| 学生 | 自行注册 | 自行设置 | 注册时不填邀请码默认分配 |

## 四、常见问题排查

| 问题 | 可能原因 | 解决 |
|------|---------|------|
| `ModuleNotFoundError` | 依赖未安装 | `pip install -r requirements.txt` |
| `Connection refused` 数据库连不上 | MySQL 未启动或密码错误 | 检查 `.env` 中的 `DB_PASSWORD`，确认 MySQL 服务已启动 |
| 启动时 `ENVIRONMENT_API_KEY 未配置` 警告 | `.env` 中 `ENVIRONMENT_API_KEY` 为占位符 | 填入实际密钥或任意非空字符串（仅消除警告） |
| 页面空白 / 500 错误 | 模板渲染失败 | 查看 `logs/` 下日志，通常是静态资源缺失 |
| 视频无法播放 | `static/videos/` 未拷贝 | 向负责人索取视频目录 |
| OCR 识别失败 | 百度 OCR 密钥未配置或额度耗尽 | 检查 `.env` 中 `BAIDU_OCR_*`，或确认百度平台额度 |
| AI 问答无响应 | `DEEPSEEK_API_KEY` 未配置 | 检查 `.env`，未配置时自动降级为离线演示 |

---

## 五、快速验证清单

启动后按以下顺序逐项验证功能是否正常：

- [ ] 首页能打开，轮播图、热门药材列表正常显示
- [ ] 用 `admin` / `123456` 能登录
- [ ] 登录后导航栏 10 个模块全部可见
- [ ] 红军路线页能打开，3D 地图能加载
- [ ] 标本列表页能打开，列表有数据
- [ ] 科普视频页能打开，视频能播放
- [ ] AI 助手页能打开，输入框可输入
- [ ] 环境监测页能打开，温湿度图表正常
- [ ] OCR 上传标本图片能识别文字
- [ ] 退出登录后回到登录页

全部 ✅ 则环境搭建完成！
