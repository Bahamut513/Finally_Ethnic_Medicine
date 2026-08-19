import os
from flask import Flask, request, jsonify
from flask_login import LoginManager
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

app = Flask(__name__)

# 模板自动重载（修改模板后无需重启）
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.jinja_env.auto_reload = True
app.jinja_env.bytecode_cache = None  # 禁用编译缓存，每次都读磁盘

# 加载配置（在蓝图导入之前）
app.config.from_object('modules.config.Config')

# Session 安全加固
app.config['SESSION_COOKIE_HTTPONLY'] = True   # 防 XSS 窃取
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # 防 CSRF
# 生产环境（HTTPS/反向代理）自动启用 Secure Cookie
if os.getenv('SESSION_SECURE', 'false').lower() == 'true':
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['PREFERRED_URL_SCHEME'] = 'https'

# 上传大小限制
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500MB

# 初始化数据库连接池
from modules.database import init_pool
init_pool()

# 上传文件夹配置
UPLOAD_FOLDER = app.config.get('UPLOAD_FOLDER', 'static/uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Flask-Login 初始化
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'auth.login'
login_manager.login_message = "请先登录后访问。"

# 从 models 导入需要的函数和类
from modules.models import get_user_by_id, User, get_specimen_id_by_name

@login_manager.user_loader
def load_user(user_id):
    user_data = get_user_by_id(user_id)
    if user_data:
        return User(user_data)
    return None

# 导入所有蓝图
from modules.auth import auth_bp
from modules.specimen import specimen_bp
from modules.admin import admin_bp
from modules.ocr import ocr_bp
from modules import environment_bp
from modules.science import science_bp
from modules.self_medical import self_bp
from modules.voice import voice_bp
from modules.ai_chat import ai_bp
from modules.api import api_bp

# 注册蓝图
app.register_blueprint(auth_bp)
app.register_blueprint(specimen_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(ocr_bp)
app.register_blueprint(environment_bp)
app.register_blueprint(science_bp)
app.register_blueprint(self_bp)
app.register_blueprint(voice_bp)
app.register_blueprint(ai_bp)
app.register_blueprint(api_bp)

# 首页路由（已包含在 specimen 蓝图中，无需重复定义）
# from modules.specimen import index

# 
@app.route('/api/material/id', methods=['GET'])
def get_material_id():
    """根据标本名称获取对应的唯一 ID（药材或腊叶）"""
    name = request.args.get('name')
    if not name:
        return jsonify({'error': '缺少 name 参数'}), 400

    # 调用 models.py 中的统一查询函数
    result = get_specimen_id_by_name(name)
    if result:
        return jsonify({'id': result['id']})
    else:
        return jsonify({'error': '未找到该标本'}), 404

# 
if __name__ == '__main__':
    debug_mode = os.getenv('FLASK_DEBUG', 'false').lower() == 'true'
    app.run(debug=debug_mode, port=5000, host='0.0.0.0')