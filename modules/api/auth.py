"""API 认证 — itsdangerous 签名 token + 混合认证

无新增依赖/表：itsdangerous 由 Flask-Login 引入，SECRET_KEY 复用 app 配置。
"""

from functools import wraps
from flask import Blueprint, request, jsonify, current_app, g
from flask_login import current_user
from itsdangerous import TimedSerializer, BadSignature, SignatureExpired

from modules.models import get_user_by_username, get_user_by_id, User, update_last_login, log_operation
from modules.auth import verify_password

TOKEN_MAX_AGE = 7 * 24 * 3600  # 7 天


def _serializer():
    return TimedSerializer(current_app.config['SECRET_KEY'], salt='api-token')


def issue_token(user_id):
    return _serializer().dumps({'uid': user_id})


def resolve_token(token):
    try:
        data = _serializer().loads(token, max_age=TOKEN_MAX_AGE)
        return data.get('uid')
    except (BadSignature, SignatureExpired):
        return None


def api_user():
    """解析当前调用者：优先 Bearer token / X-API-Token，其次 Flask-Login session"""
    token = (request.headers.get('Authorization') or '').replace('Bearer ', '', 1).strip()
    if not token:
        token = request.headers.get('X-API-Token', '').strip()
    if token:
        uid = resolve_token(token)
        if uid is None:
            return None
        ud = get_user_by_id(uid)
        return User(ud) if ud else None
    if current_user.is_authenticated:
        return current_user
    return None


def api_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        u = api_user()
        if u is None:
            return jsonify({'success': False, 'message': '未授权，请先登录'}), 401
        g.api_user = u
        return f(*args, **kwargs)
    return wrapper


auth_api = Blueprint('api_auth', __name__)


@auth_api.route('/auth/login', methods=['POST'])
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return jsonify({'success': False, 'message': '请输入用户名和密码'}), 400

    user_data = get_user_by_username(username)
    if not user_data or not verify_password(user_data['Password'], password):
        return jsonify({'success': False, 'message': '账号或密码错误'}), 401

    user = User(user_data)
    update_last_login(user.id)
    log_operation(user.id, 'api.login', 'api', f'API登录: {username}', request.remote_addr or '')
    return jsonify({
        'success': True,
        'token': issue_token(user.id),
        'user': {
            'id': user.id,
            'username': user.username,
            'real_name': user.real_name,
            'role': user.role,
            'avatar': user.avatar,
        }
    })


@auth_api.route('/auth/me', methods=['GET'])
@api_required
def me():
    u = g.api_user
    return jsonify({
        'success': True,
        'user': {
            'id': u.id,
            'username': u.username,
            'real_name': u.real_name,
            'role': u.role,
            'avatar': u.avatar,
        }
    })
