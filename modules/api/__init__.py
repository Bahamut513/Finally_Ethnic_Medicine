"""3.0 API 层 — REST 接口，支持小程序/移动端/第三方调用

统一前缀 /api/，返回 {success, ...}。
认证：itsdangerous 签名 token（Authorization: Bearer 或 X-API-Token），
同时兼容 Flask-Login session（Web 与小程共享端点）。
"""

from flask import Blueprint

api_bp = Blueprint('api', __name__, url_prefix='/api')

from . import auth, specimens, plants, knowledge, stats, user  # noqa: E402,F401

# 子模块各自定义独立 Blueprint，统一挂载到 /api 下（嵌套蓝图）
for _sub in (auth.auth_api, specimens.specimens_api, plants.plants_api,
             knowledge.knowledge_api, stats.stats_api, user.user_api):
    api_bp.register_blueprint(_sub)
