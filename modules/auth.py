from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from .models import User, get_user_by_username, add_user, update_user_password
from .config import Config
import time
import re

auth_bp = Blueprint('auth', __name__)

# 简易登录频率限制（内存缓存，单进程有效）
_login_attempts = {}  # {ip: [(timestamp, ...), ...]}

def _check_rate_limit(ip, max_attempts=5, window=60):
    """检查指定 IP 在 window 秒内是否超过 max_attempts 次尝试"""
    now = time.time()
    attempts = _login_attempts.get(ip, [])
    # 清理超时的记录
    attempts = [t for t in attempts if now - t < window]
    _login_attempts[ip] = attempts
    if len(attempts) >= max_attempts:
        return False
    return True

def _record_login_attempt(ip):
    """记录一次登录尝试"""
    now = time.time()
    _login_attempts.setdefault(ip, []).append(now)


def verify_password(stored, provided):
    """验证密码：支持哈希和明文兼容"""
    if not stored:
        return False
    if '$' not in stored:
        return stored == provided
    try:
        return check_password_hash(stored, provided)
    except Exception:
        return False


def _validate_password_strength(password, username=''):
    """校验密码强度。保持现有登录体系不变，只提高新密码门槛。"""
    errors = []
    password = password or ''
    username = (username or '').strip().lower()

    if len(password) < 10:
        errors.append('密码长度不能少于10位')
    if len(password) > 128:
        errors.append('密码长度不能超过128位')
    if not re.search(r'[a-z]', password):
        errors.append('密码需包含至少一个小写字母')
    if not re.search(r'[A-Z]', password):
        errors.append('密码需包含至少一个大写字母')
    if not re.search(r'[0-9]', password):
        errors.append('密码需包含至少一个数字')
    if not re.search(r'[^A-Za-z0-9]', password):
        errors.append('密码需包含至少一个特殊字符')
    if username and username in password.lower():
        errors.append('密码不能包含完整的学号/工号')
    common = {'1234567890','12345678','password','password123','qwertyuiop','qwerty123','admin123','1111111111','0000000000'}
    if password.lower() in common:
        errors.append('密码过于常见，请换一个更难猜的密码')
    if re.search(r'(.)\\1\\1\\1', password):
        errors.append('密码不能连续重复同一个字符4次以上')
    return errors


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('specimen.index'))

    if request.method == 'POST':
        # 优先使用代理转发的真实 IP（兼容 Nginx/CDN）
        ip = (request.headers.get('X-Forwarded-For', '').split(',')[0].strip()
              or request.headers.get('X-Real-IP', '')
              or request.remote_addr
              or '127.0.0.1')

        # 频率限制
        if not _check_rate_limit(ip, max_attempts=5, window=60):
            flash('登录尝试过于频繁，请60秒后再试。', 'error')
            return render_template('login.html')

        _record_login_attempt(ip)

        username = request.form.get('username')
        password = request.form.get('password')

        user_data = get_user_by_username(username)

        if user_data and verify_password(user_data['Password'], password):
            # 如果是明文密码，自动升级为哈希存储
            import re as _re
            if not _re.match(r'^[a-z]+:', user_data['Password'] or ''):
                update_user_password(user_data['UserID'],
                                     generate_password_hash(password))

            user = User(user_data)
            login_user(user)
            # 登录成功，清除该 IP 的尝试记录
            _login_attempts.pop(ip, None)
            # 更新最后登录时间
            from .models import update_last_login
            update_last_login(user.id)
            flash('登录成功！', 'success')
            return redirect(url_for('specimen.index'))
        else:
            flash('账号或密码错误，请检查。', 'error')

    return render_template('login.html')


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('specimen.index'))

    if request.method == 'POST':
        username = request.form.get('username')
        real_name = request.form.get('real_name')
        password = request.form.get('password')
        confirm = request.form.get('confirm_password')
        role = request.form.get('role', 'Student').strip()

        # 输入长度校验
        if not username or len(username) > 50:
            flash('学号/工号无效（1-50字符）。', 'error')
            return render_template('register.html')
        if not real_name or len(real_name) > 50:
            flash('真实姓名无效（1-50字符）。', 'error')
            return render_template('register.html')

        if password != confirm:
            flash('两次输入的密码不一致！', 'error')
            return render_template('register.html')

        # 密码强度校验
        pwd_errors = _validate_password_strength(password, username)
        if pwd_errors:
            for err in pwd_errors:
                flash(err, 'error')
            return render_template('register.html')

        if get_user_by_username(username):
            flash('该学号/工号已被注册！', 'error')
            return render_template('register.html')

        if role not in ('Student', 'Teacher'):
            flash('请选择有效的注册身份！', 'error')
            return render_template('register.html')

        # 教师注册需校验邀请码，防止任何人自封教师（教师拥有审核/删除权限）
        if role == 'Teacher':
            invite_code = request.form.get('invite_code', '').strip()
            if not invite_code:
                flash('注册教师身份需填写邀请码！', 'error')
                return render_template('register.html')
            from .config import Config
            if invite_code != Config.TEACHER_INVITE_CODE:
                flash('教师邀请码不正确，注册失败！', 'error')
                return render_template('register.html')

        hashed_pw = generate_password_hash(password)
        if add_user(username, hashed_pw, real_name, role=role):
            flash('注册成功！请登录。', 'success')
            return redirect(url_for('auth.login'))
        else:
            flash('注册失败，请联系管理员。', 'error')

    return render_template('register.html')


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('specimen.index'))
